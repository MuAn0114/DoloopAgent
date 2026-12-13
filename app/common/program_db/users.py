"""회원·세션·검색 기본값 저장. 사업 DB에 함께 둔다."""
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from app.common.db_connection import connect_db

PROFILE_FIELDS = ('age', 'gender', 'job', 'household', 'income', 'special', 'life', 'region', 'interests')


class UserStore:
    def create(self, email, password_hash):
        """이미 가입된 이메일이면 None."""
        try:
            with connect_db('PROGRAM') as conn:
                return conn.execute('INSERT INTO users(email, password_hash) VALUES (%s,%s) RETURNING id',
                                    (email, password_hash)).fetchone()['id']
        except UniqueViolation:
            return None

    def login_identity(self, provider, subject, email):
        """외부 계정의 (회원 id, 새로 만들었는지). 처음이면 회원을 만든다. 같은 이메일의 기존 회원이 있으면 None."""
        try:
            with connect_db('PROGRAM') as conn:
                row = conn.execute('SELECT user_id FROM user_identities WHERE provider=%s AND subject=%s',
                                   (provider, subject)).fetchone()
                if row:
                    return row['user_id'], False
                user_id = conn.execute('INSERT INTO users(email) VALUES (%s) RETURNING id', (email,)).fetchone()['id']
                conn.execute('INSERT INTO user_identities(provider, subject, user_id) VALUES (%s,%s,%s)',
                             (provider, subject, user_id))
                return user_id, True
        except UniqueViolation:
            return None

    def find_by_email(self, email):
        with connect_db('PROGRAM') as conn:
            return conn.execute('SELECT id, email, password_hash FROM users WHERE email=%s', (email,)).fetchone()

    def create_session(self, user_id, token_hash, days):
        with connect_db('PROGRAM') as conn:
            # 만료된 세션은 새 로그인 때 함께 정리한다.
            conn.execute('DELETE FROM user_sessions WHERE expires_at < now()')
            conn.execute("INSERT INTO user_sessions VALUES (%s,%s, now() + make_interval(days => %s))",
                         (token_hash, user_id, days))

    def user_for_session(self, token_hash):
        with connect_db('PROGRAM') as conn:
            return conn.execute('''SELECT u.id, u.email FROM user_sessions s JOIN users u ON u.id=s.user_id
                                   WHERE s.token_hash=%s AND s.expires_at > now()''', (token_hash,)).fetchone()

    def delete_session(self, token_hash):
        with connect_db('PROGRAM') as conn:
            conn.execute('DELETE FROM user_sessions WHERE token_hash=%s', (token_hash,))

    def get_profile(self, user_id):
        with connect_db('PROGRAM') as conn:
            row = conn.execute(f'SELECT {", ".join(PROFILE_FIELDS)} FROM user_profiles WHERE user_id=%s', (user_id,)).fetchone()
        return dict(row) if row else None

    def save_profile(self, user_id, profile):
        values = {**{k: profile.get(k) for k in PROFILE_FIELDS}, 'user_id': user_id,
                  'interests': Jsonb(profile.get('interests') or [])}
        columns = ', '.join(PROFILE_FIELDS)
        placeholders = ', '.join(f'%({k})s' for k in PROFILE_FIELDS)
        updates = ', '.join(f'{k}=EXCLUDED.{k}' for k in PROFILE_FIELDS)
        with connect_db('PROGRAM') as conn:
            conn.execute(f'''INSERT INTO user_profiles(user_id, {columns}) VALUES (%(user_id)s, {placeholders})
                ON CONFLICT (user_id) DO UPDATE SET {updates}, updated_at=now()''', values)
