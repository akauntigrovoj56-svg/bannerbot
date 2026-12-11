import os
import asyncpg
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

_pool: asyncpg.Pool | None = None

async def init():
    global _pool
    url = os.environ['DATABASE_URL']
    # asyncpg receives TLS via its ssl argument; strip libpq-only URL parameters.
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in {'sslmode', 'channel_binding'}]
    clean_url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
    use_tls = 'neon.tech' in parts.hostname if parts.hostname else False
    _pool = await asyncpg.create_pool(clean_url, min_size=1, max_size=int(os.getenv('DB_POOL_MAX', '5')), command_timeout=60, ssl='require' if use_tls else None)
    async with _pool.acquire() as c:
        await c.execute('''CREATE TABLE IF NOT EXISTS users(
            user_id BIGINT PRIMARY KEY, username TEXT, first_seen BIGINT NOT NULL,
            free_used INTEGER NOT NULL DEFAULT 0, sub_until BIGINT NOT NULL DEFAULT 0,
            forever INTEGER NOT NULL DEFAULT 0, videos INTEGER NOT NULL DEFAULT 0)''')
        await c.execute('''CREATE TABLE IF NOT EXISTS grants(
            id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, days INTEGER NOT NULL,
            stars INTEGER NOT NULL DEFAULT 0, admin_id BIGINT NOT NULL, ts BIGINT NOT NULL)''')

async def close():
    if _pool:
        await _pool.close()

async def q(sql, *args, one=False, commit=False):
    async with _pool.acquire() as c:
        if commit:
            return await c.execute(sql, *args)
        rows = await c.fetch(sql, *args)
        return rows[0] if one and rows else (None if one else rows)

async def upsert_user(uid, username):
    import time
    await q('''INSERT INTO users(user_id,username,first_seen) VALUES($1,$2,$3)
        ON CONFLICT(user_id) DO UPDATE SET username=EXCLUDED.username''', uid, (username or '').lower(), int(time.time()), commit=True)

async def get_user(uid):
    return await q('SELECT * FROM users WHERE user_id=$1', uid, one=True)

async def find_user(value):
    value = value.strip().lstrip('@').lower()
    if value.isdigit(): return await get_user(int(value))
    return await q('SELECT * FROM users WHERE username=$1', value, one=True)

def has_sub(u):
    import time
    return bool(u and (u['forever'] or u['sub_until'] > time.time()))

async def has_access(uid):
    u = await get_user(uid)
    return bool(u and (has_sub(u) or u['free_used'] < 1))

async def mark_used(uid):
    u = await get_user(uid)
    if has_sub(u):
        await q('UPDATE users SET videos=videos+1 WHERE user_id=$1', uid, commit=True)
    else:
        await q('UPDATE users SET videos=videos+1,free_used=1 WHERE user_id=$1', uid, commit=True)

async def grant(uid, days, stars, admin_id):
    import time
    now = int(time.time())
    async with _pool.acquire() as c:
        async with c.transaction():
            if days == 0:
                await c.execute('UPDATE users SET forever=1 WHERE user_id=$1', uid)
            else:
                u = await c.fetchrow('SELECT sub_until FROM users WHERE user_id=$1 FOR UPDATE', uid)
                base = max(u['sub_until'], now)
                await c.execute('UPDATE users SET sub_until=$1 WHERE user_id=$2', base + days*86400, uid)
            await c.execute('INSERT INTO grants(user_id,days,stars,admin_id,ts) VALUES($1,$2,$3,$4,$5)', uid, days, stars, admin_id, now)

async def stats():
    import time
    now = int(time.time())
    r = await q('''SELECT COUNT(*) users,
        COUNT(*) FILTER(WHERE first_seen>$1) new_24h,
        COUNT(*) FILTER(WHERE forever=0 AND sub_until>$2) active,
        COUNT(*) FILTER(WHERE forever=1) forever,
        COUNT(*) FILTER(WHERE free_used=1) free_used,
        COALESCE(SUM(videos),0) videos FROM users''', now-86400, now, one=True)
    g = await q('''SELECT COUNT(*) grants,COALESCE(SUM(stars),0) stars_total,
        COALESCE(SUM(stars) FILTER(WHERE ts>$1),0) stars_7d,
        COALESCE(SUM(stars) FILTER(WHERE ts>$2),0) stars_30d FROM grants''', now-7*86400, now-30*86400, one=True)
    return {**dict(r), **dict(g)}

async def subscribers(limit=30):
    import time
    return await q('SELECT * FROM users WHERE forever=1 OR sub_until>$1 ORDER BY forever DESC,sub_until DESC LIMIT $2', int(time.time()), limit)
