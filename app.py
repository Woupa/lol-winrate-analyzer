from flask import Flask, render_template, request, jsonify
import requests
import time
import threading
import uuid
import sqlite3
import json
import os
from datetime import datetime
from collections import defaultdict

app = Flask(__name__)

DB_PATH = os.path.join(os.path.dirname(__file__), 'data', 'matches.db')
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

PLATFORM_MAP = {
    'EUW': 'euw1',  'EUNE': 'eun1', 'NA': 'na1',
    'KR':  'kr',    'BR':   'br1',   'JP': 'jp1',
    'RU':  'ru',    'TR':   'tr1',   'LAN': 'la1',
    'LAS': 'la2',   'OCE':  'oc1',
}
REGIONAL_MAP = {
    'EUW': 'europe', 'EUNE': 'europe', 'TR': 'europe', 'RU': 'europe',
    'NA': 'americas', 'BR': 'americas', 'LAN': 'americas', 'LAS': 'americas',
    'KR': 'asia', 'JP': 'asia', 'OCE': 'sea',
}
QUEUE_NAMES = {
    0:    'Custom',
    400:  'Normal Draft',
    420:  'Solo/Duo',
    430:  'Normal Blind',
    440:  'Flex',
    450:  'ARAM',
    480:  'Swiftplay',
    490:  'Quickplay',
    700:  'Clash',
    720:  'ARAM Clash',
    830:  'Bots Intro',
    840:  'Bots Débutant',
    850:  'Bots Intermédiaire',
    900:  'ARURF',
    1020: 'One for All',
    1300: 'Nexus Blitz',
    1400: 'Ultimate Spellbook',
    1700: 'Arena',
    1900: 'URF',
}
DAYS_FR   = ['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche']
MONTHS_FR = ['Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Jun', 'Jul', 'Aoû', 'Sep', 'Oct', 'Nov', 'Déc']

jobs = {}


# ── Database ──────────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS matches (
                match_id   TEXT PRIMARY KEY,
                puuid      TEXT NOT NULL,
                game_ts    INTEGER,
                win        INTEGER,
                champion   TEXT,
                queue_id   INTEGER,
                raw        TEXT
            )
        ''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_puuid ON matches(puuid)')
        conn.commit()

def get_cached_ids(puuid):
    with get_db() as conn:
        rows = conn.execute('SELECT match_id FROM matches WHERE puuid=?', (puuid,)).fetchall()
    return {r['match_id'] for r in rows}

def save_match(puuid, match_id, info, player):
    with get_db() as conn:
        conn.execute('''
            INSERT OR IGNORE INTO matches (match_id, puuid, game_ts, win, champion, queue_id, raw)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            match_id, puuid,
            info.get('gameCreation'),
            int(player.get('win', False)),
            player.get('championName', 'Unknown'),
            info.get('queueId', 0),
            json.dumps({'info': info}),
        ))
        conn.commit()

def load_all_matches(puuid):
    with get_db() as conn:
        rows = conn.execute(
            'SELECT match_id, game_ts, win, champion, queue_id FROM matches WHERE puuid=? ORDER BY game_ts DESC',
            (puuid,)
        ).fetchall()
    return [dict(r) for r in rows]

def get_cache_stats(puuid):
    with get_db() as conn:
        row = conn.execute(
            'SELECT COUNT(*) as cnt, MIN(game_ts) as oldest, MAX(game_ts) as newest FROM matches WHERE puuid=?',
            (puuid,)
        ).fetchone()
    if not row or not row['cnt']:
        return None
    return {
        'count':  row['cnt'],
        'oldest': datetime.fromtimestamp(row['oldest'] / 1000).strftime('%d/%m/%Y') if row['oldest'] else None,
        'newest': datetime.fromtimestamp(row['newest'] / 1000).strftime('%d/%m/%Y') if row['newest'] else None,
    }

init_db()


# ── Helpers ───────────────────────────────────────────────────────────────────

def wr(wins, total):
    return round(wins / total * 100) if total > 0 else None

def new_counter():
    return {'w': 0, 't': 0}

def riot_get(url, headers, params=None, retries=3):
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=headers, params=params, timeout=15)
            if r.status_code == 429:
                wait = int(r.headers.get('Retry-After', 10)) + 1
                time.sleep(wait)
                continue
            return r
        except requests.RequestException:
            if attempt == retries - 1:
                raise
            time.sleep(3)


# ── Analysis worker ───────────────────────────────────────────────────────────

def run_analysis(job_id, params):
    job = jobs[job_id]
    api_key   = params.get('api_key', '').strip()
    game_name = params['game_name']
    tag_line  = params['tag_line']
    region    = params['region'].upper()

    platform = PLATFORM_MAP.get(region, 'euw1')
    regional = REGIONAL_MAP.get(region, 'europe')
    headers  = {'X-Riot-Token': api_key}

    try:
        # ── 1. Resolve PUUID ────────────────────────────────────────────────
        job['step'] = 'Recherche du compte Riot...'
        r = riot_get(
            f'https://{regional}.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{game_name}/{tag_line}',
            headers
        )
        if r.status_code == 403 or r.status_code == 401:
            # Try to work from cache without a valid key
            job['step'] = 'Clé invalide — vérification du cache...'
            # We can't resolve PUUID without API, but check if we have data already
            with get_db() as conn:
                row = conn.execute(
                    "SELECT puuid FROM matches WHERE puuid LIKE ? LIMIT 1",
                    (f'%',)
                ).fetchone()
            if row:
                job['error'] = (
                    'Clé API expirée. Régénère-la sur developer.riotgames.com\n'
                    'Si tu veux juste revoir tes stats sans re-fetcher, laisse la clé vide et relance.'
                )
            else:
                job['error'] = 'Clé API expirée ou invalide — aucun cache disponible. Régénère-la sur developer.riotgames.com'
            job['status'] = 'error'
            return
        if r.status_code == 404:
            job.update({'error': f'Compte "{game_name}#{tag_line}" introuvable sur {region}.', 'status': 'error'})
            return
        if r.status_code != 200:
            job.update({'error': f'Erreur API ({r.status_code}): {r.text[:300]}', 'status': 'error'})
            return

        account = r.json()
        puuid   = account['puuid']
        display = f"{account.get('gameName', game_name)}#{account.get('tagLine', tag_line)}"
        job['step'] = f'Compte trouvé : {display}'

        # ── 2. Cache stats ──────────────────────────────────────────────────
        cached_ids  = get_cached_ids(puuid)
        cache_stats = get_cache_stats(puuid)
        job['cache_count'] = len(cached_ids)
        if cache_stats:
            job['step'] = f'{len(cached_ids)} matchs en cache ({cache_stats["oldest"]} → {cache_stats["newest"]}). Recherche des nouveaux...'
        time.sleep(1.3)

        # ── 3. Fetch match ID list, find new ones ───────────────────────────
        all_remote_ids = []
        for start in range(0, 500, 100):
            r = riot_get(
                f'https://{regional}.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids',
                headers, params={'start': start, 'count': 100},
            )
            time.sleep(1.3)
            if r is None or r.status_code != 200:
                break
            batch = r.json()
            if not batch:
                break
            all_remote_ids.extend(batch)
            # Stop once we hit IDs we already have
            if cached_ids and any(mid in cached_ids for mid in batch):
                break

        new_ids = [mid for mid in all_remote_ids if mid not in cached_ids]
        job['new_count'] = len(new_ids)

        if new_ids:
            job['total'] = len(new_ids)
            job['step']  = f'{len(new_ids)} nouveaux matchs à télécharger ({len(cached_ids)} déjà en cache)...'

            for i, mid in enumerate(new_ids):
                job['progress'] = i + 1
                job['step'] = f'Téléchargement {i + 1}/{len(new_ids)} (cache: {len(cached_ids) + i} matchs)'

                r = riot_get(
                    f'https://{regional}.api.riotgames.com/lol/match/v5/matches/{mid}',
                    headers
                )
                time.sleep(1.3)
                if r is None or r.status_code != 200:
                    continue

                info   = r.json().get('info', {})
                player = next((p for p in info.get('participants', []) if p.get('puuid') == puuid), None)
                if player:
                    save_match(puuid, mid, info, player)
        else:
            job['step'] = f'Cache à jour — {len(cached_ids)} matchs disponibles.'

        # ── 4. Load all cached matches & aggregate ──────────────────────────
        job['step'] = 'Calcul des statistiques...'
        all_matches = load_all_matches(puuid)

        if not all_matches:
            job.update({'error': 'Aucun match disponible.', 'status': 'error'})
            return

        by_hour      = {i: {'w': 0, 't': 0} for i in range(24)}
        by_day       = {i: {'w': 0, 't': 0} for i in range(7)}
        by_month     = {i: {'w': 0, 't': 0} for i in range(1, 13)}
        by_month_year = defaultdict(new_counter)
        by_queue      = defaultdict(new_counter)
        by_champ      = defaultdict(new_counter)
        total_w = total_t = 0

        for m in all_matches:
            win  = bool(m['win'])
            date = datetime.fromtimestamp(m['game_ts'] / 1000)
            qn   = QUEUE_NAMES.get(m['queue_id'], f"Queue {m['queue_id']}")
            ym   = f"{date.year}-{date.month:02d}"

            total_t += 1
            if win: total_w += 1

            by_hour[date.hour]['t'] += 1
            if win: by_hour[date.hour]['w'] += 1

            by_day[date.weekday()]['t'] += 1
            if win: by_day[date.weekday()]['w'] += 1

            by_month[date.month]['t'] += 1
            if win: by_month[date.month]['w'] += 1

            by_month_year[ym]['t'] += 1
            if win: by_month_year[ym]['w'] += 1

            by_queue[qn]['t'] += 1
            if win: by_queue[qn]['w'] += 1

            by_champ[m['champion']]['t'] += 1
            if win: by_champ[m['champion']]['w'] += 1

        # ── 5. Format series ────────────────────────────────────────────────
        hour_data  = [{'label': f'{i:02d}h', 'wins': by_hour[i]['w'],  'total': by_hour[i]['t'],  'wr': wr(by_hour[i]['w'],  by_hour[i]['t'])}  for i in range(24)]
        day_data   = [{'label': DAYS_FR[i],   'wins': by_day[i]['w'],   'total': by_day[i]['t'],   'wr': wr(by_day[i]['w'],   by_day[i]['t'])}   for i in range(7)]
        month_data = [{'label': MONTHS_FR[i-1],'wins':by_month[i]['w'],'total': by_month[i]['t'], 'wr': wr(by_month[i]['w'], by_month[i]['t'])} for i in range(1, 13)]
        timeline_data = sorted(
            [{'label': k, 'wins': v['w'], 'total': v['t'], 'wr': wr(v['w'], v['t'])} for k, v in by_month_year.items()],
            key=lambda x: x['label']
        )
        queue_data = sorted(
            [{'label': k, 'wins': v['w'], 'total': v['t'], 'wr': wr(v['w'], v['t'])} for k, v in by_queue.items()],
            key=lambda x: -x['total']
        )
        champ_data = sorted(
            [{'label': k, 'wins': v['w'], 'total': v['t'], 'wr': wr(v['w'], v['t'])} for k, v in by_champ.items()],
            key=lambda x: -x['total']
        )[:20]

        # ── 6. Insights ─────────────────────────────────────────────────────
        vh = [h for h in hour_data  if h['total'] >= 5]
        vd = [d for d in day_data   if d['total'] >= 5]
        vm = [m for m in month_data if m['total'] >= 5]
        vc = [c for c in champ_data if c['total'] >= 5]

        best_hour  = max(vh, key=lambda x: x['wr']) if vh else None
        worst_hour = min(vh, key=lambda x: x['wr']) if vh else None
        best_day   = max(vd, key=lambda x: x['wr']) if vd else None
        worst_day  = min(vd, key=lambda x: x['wr']) if vd else None
        best_month = max(vm, key=lambda x: x['wr']) if vm else None
        best_champ = max(vc, key=lambda x: x['wr']) if vc else None
        most_played = champ_data[0] if champ_data else None
        best_queue  = max(queue_data, key=lambda x: x['wr']) if queue_data else None
        overall_wr  = wr(total_w, total_t)

        insights = []
        if best_hour and worst_hour and best_hour['label'] != worst_hour['label']:
            diff = best_hour['wr'] - worst_hour['wr']
            insights.append({'icon': '🕐', 'title': 'Heure optimale',
                'text': f"Joue à {best_hour['label']} ({best_hour['wr']}% WR) plutôt qu'à {worst_hour['label']} ({worst_hour['wr']}% WR) — {diff}% d'écart."})
        if best_day and worst_day and best_day['label'] != worst_day['label']:
            insights.append({'icon': '📅', 'title': 'Meilleur jour',
                'text': f"Le {best_day['label']} est ton meilleur jour ({best_day['wr']}% WR). Évite le {worst_day['label']} ({worst_day['wr']}% WR)."})
        if best_month:
            insights.append({'icon': '📆', 'title': 'Saison de forme',
                'text': f"Tu performes mieux en {best_month['label']} ({best_month['wr']}% WR sur {best_month['total']} parties)."})
        if best_champ:
            insights.append({'icon': '⚔', 'title': 'Champion recommandé',
                'text': f"{best_champ['label']} est ton champion le plus efficace : {best_champ['wr']}% WR sur {best_champ['total']} parties."})
        if best_queue:
            insights.append({'icon': '🎮', 'title': 'Mode de jeu',
                'text': f"Ton meilleur WR est en {best_queue['label']} ({best_queue['wr']}% sur {best_queue['total']} parties)."})
        if len(timeline_data) >= 2:
            last = timeline_data[-1]
            prev = timeline_data[-2]
            diff = last['wr'] - prev['wr']
            if abs(diff) >= 5:
                insights.append({'icon': '📈' if diff > 0 else '📉', 'title': 'Tendance récente',
                    'text': f"Tendance {'positive' if diff > 0 else 'négative'} : {'+' if diff > 0 else ''}{diff}% entre {prev['label']} et {last['label']}."})

        cs = get_cache_stats(puuid)
        job['result'] = {
            'account': display,
            'total_games': total_t,
            'total_wins': total_w,
            'overall_wr': overall_wr,
            'cache_info': cs,
            'new_fetched': len(new_ids),
            'hour_data': hour_data,
            'day_data': day_data,
            'month_data': month_data,
            'timeline_data': timeline_data,
            'queue_data': queue_data,
            'champ_data': champ_data,
            'best_hour': best_hour,
            'worst_hour': worst_hour,
            'best_day': best_day,
            'best_month': best_month,
            'best_champ': best_champ,
            'most_played': most_played,
            'insights': insights,
        }
        job['status'] = 'done'
        job['step']   = 'Analyse terminée !'

    except Exception as e:
        import traceback
        job.update({'error': f'Erreur : {str(e)}\n{traceback.format_exc()[:400]}', 'status': 'error'})


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/cache-info', methods=['POST'])
def cache_info():
    """Return cache stats for a given riot_id without needing an API key."""
    data      = request.json or {}
    riot_id   = data.get('riot_id', '')
    # We can't resolve PUUID without API key, so we just return total cache size
    with get_db() as conn:
        row = conn.execute('SELECT COUNT(DISTINCT puuid) as accounts, COUNT(*) as total FROM matches').fetchone()
    return jsonify({'accounts': row['accounts'], 'total_matches': row['total']})


@app.route('/api/analyze', methods=['POST'])
def start_analyze():
    data    = request.json or {}
    riot_id = data.get('riot_id', '')
    parts   = riot_id.split('#', 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return jsonify({'error': 'Format invalide — utilise Pseudo#TAG (ex: Woupa784#EUW)'}), 400

    job_id = str(uuid.uuid4())
    jobs[job_id] = {'status': 'running', 'progress': 0, 'total': 0,
                    'step': 'Initialisation...', 'result': None, 'error': None,
                    'cache_count': 0, 'new_count': 0}

    t = threading.Thread(target=run_analysis, args=(job_id, {
        'api_key':   data.get('api_key', ''),
        'game_name': parts[0],
        'tag_line':  parts[1],
        'region':    data.get('region', 'EUW'),
    }), daemon=True)
    t.start()
    return jsonify({'job_id': job_id})


@app.route('/api/status/<job_id>')
def get_status(job_id):
    job = jobs.get(job_id)
    if not job:
        return jsonify({'error': 'Job introuvable'}), 404
    payload = {k: v for k, v in job.items() if k != 'result'}
    if job['status'] == 'done':
        payload['result'] = job['result']
    return jsonify(payload)


if __name__ == '__main__':
    print("╔════════════════════════════════════════╗")
    print("║  LoL Winrate Analyzer — localhost:5000  ║")
    print(f"║  Cache : {DB_PATH}")
    print("╚════════════════════════════════════════╝")
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
