"""Local chat persistence; identifiers never become arbitrary filesystem paths."""
import json
from filecmp import cmp
from pathlib import Path
import sqlite3
import shutil
import time
import uuid
import tempfile
from contextlib import contextmanager


def ident(): return uuid.uuid4().hex


class Store:
    def __init__(self, root, memory=False):
        self.memory=memory
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.uploads=self.root/'attachments';self.uploads.mkdir(exist_ok=True)
        self.speech=self.root/'speech';self.speech.mkdir(exist_ok=True)
        self.path=f'file:v6-temp-{ident()}?mode=memory&cache=shared' if memory else self.root/'chats.sqlite3'
        self._anchor=sqlite3.connect(self.path,uri=True,check_same_thread=False) if memory else None
        with self.db() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS project_context(
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,title TEXT,created REAL,updated REAL,
                project_id TEXT REFERENCES projects(id) ON DELETE SET NULL);
            CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
                role TEXT,text TEXT,attachments TEXT,status TEXT,created REAL);
            CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id);
            CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY,chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
                name TEXT,kind TEXT,mime TEXT,path TEXT,size INTEGER,note TEXT);
            CREATE TABLE IF NOT EXISTS image_exports(
                attachment_id TEXT PRIMARY KEY REFERENCES attachments(id) ON DELETE CASCADE, path TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reply_budgets(
                id INTEGER PRIMARY KEY CHECK(id=1), instant INTEGER NOT NULL, balanced INTEGER NOT NULL, extended INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS project_notes(
                chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE, notes TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS task_runs(id TEXT PRIMARY KEY,
                chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,message_id TEXT,data TEXT);
            CREATE TABLE IF NOT EXISTS reply_feedback(
                message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                rating INTEGER NOT NULL CHECK(rating IN (-1,1)), family TEXT NOT NULL);
            ''')
            if 'project_id' not in {row['name'] for row in db.execute('PRAGMA table_info(chats)')}:
                db.execute('ALTER TABLE chats ADD COLUMN project_id TEXT REFERENCES projects(id) ON DELETE SET NULL')
            # A process restart must not leave a reply looking perpetually active.
            db.execute("UPDATE messages SET status='interrupted' WHERE status='streaming'")

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=15,uri=self.memory);db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db: yield db
        finally: db.close()

    def chats(self):
        with self.db() as db:
            return [dict(r) for r in db.execute("""SELECT c.* FROM chats c WHERE EXISTS (
                SELECT 1 FROM messages m WHERE m.chat_id=c.id
                    AND (m.role='user' OR trim(m.text)<>'' OR m.attachments<>'[]')) ORDER BY c.updated DESC""")]

    def projects(self):
        with self.db() as db:
            return [dict(r) for r in db.execute('SELECT * FROM projects ORDER BY name COLLATE NOCASE,id')]

    def search_chats(self, query):
        query=query.strip()
        if not query:return []
        with self.db() as db:
            rows=db.execute("""WITH hits AS (
                SELECT c.id AS chat_id, c.title, c.updated, NULL AS message_id, c.title AS content, 'Title' AS kind
                FROM chats c WHERE EXISTS (SELECT 1 FROM messages m WHERE m.chat_id=c.id
                    AND (m.role='user' OR trim(m.text)<>'' OR m.attachments<>'[]'))
                UNION ALL
                SELECT c.id,c.title,m.created,m.id,m.text,'Message'
                FROM messages m JOIN chats c ON c.id=m.chat_id WHERE m.status!='streaming'
                UNION ALL
                SELECT c.id,c.title,m.created,m.id,a.name,'File'
                FROM messages m JOIN chats c ON c.id=m.chat_id JOIN json_each(m.attachments) ref
                JOIN attachments a ON a.id=ref.value AND a.chat_id=c.id
            ), matched AS (
                SELECT *,instr(lower(content),lower(?)) AS position FROM hits
            )
            SELECT chat_id,title,message_id,kind,
                   CASE WHEN position>41 THEN '…' ELSE '' END ||
                   substr(content,max(1,position-40),160) ||
                   CASE WHEN length(content)>max(1,position-40)+159 THEN '…' ELSE '' END AS snippet
            FROM matched WHERE position>0
            ORDER BY kind!='Title',updated DESC LIMIT 60""",(query,)).fetchall()
        return [dict(row) for row in rows]

    def shared_context(self,project_id,values=None):
        with self.db() as db:
            self._check_project(db,project_id)
            if values is not None:
                db.execute('INSERT INTO project_context VALUES (?,?) ON CONFLICT(project_id) DO UPDATE SET data=excluded.data',
                           (project_id,json.dumps(values)))
                return values
            row=db.execute('SELECT data FROM project_context WHERE project_id=?',(project_id,)).fetchone()
            return json.loads(row['data']) if row else dict(instructions='',links=[],files=[])

    def create_project(self,name):
        name=name.strip()
        if not name:raise ValueError('Give this project a name.')
        project=dict(id=ident(),name=name)
        with self.db() as db:
            db.execute('INSERT INTO projects VALUES(:id,:name)',project)
        return project

    def move_chat(self,chat_id,project_id):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            self._check_project(db,project_id)
            if not db.execute('UPDATE chats SET project_id=? WHERE id=?',(project_id,chat_id)).rowcount:
                raise KeyError('Saved chat not found')

    @staticmethod
    def _check_project(db,project_id):
        if project_id is not None and not db.execute('SELECT 1 FROM projects WHERE id=?',(project_id,)).fetchone():
            raise KeyError('Project not found')

    def generated_images(self):
        with self.db() as db:
            rows=db.execute("""SELECT a.id, a.chat_id, c.title,
                (SELECT m.id FROM messages m JOIN json_each(m.attachments) ref
                 WHERE m.chat_id=a.chat_id AND m.role='assistant' AND ref.value=a.id
                 ORDER BY m.rowid LIMIT 1) AS message_id
                FROM attachments a JOIN chats c ON c.id=a.chat_id
                WHERE a.kind='image' AND a.mime='image/png' AND a.name='Generated image.png' AND a.note=''
                ORDER BY a.rowid DESC""")
            return [dict(row,url='/api/attachments/'+row['id']) for row in rows]

    def reply_budgets(self):
        with self.db() as db:
            row=db.execute('SELECT instant, balanced, extended FROM reply_budgets WHERE id=1').fetchone()
            return dict(row) if row else {}

    def project_notes(self, chat_id, notes=None):
        with self.db() as db:
            if notes is not None:
                db.execute('INSERT INTO project_notes VALUES (?, ?) ON CONFLICT(chat_id) DO UPDATE SET notes=excluded.notes',
                           (chat_id, notes))
                return notes
            row=db.execute('SELECT notes FROM project_notes WHERE chat_id=?',(chat_id,)).fetchone()
            return row['notes'] if row else ''

    def save_reply_budgets(self, budgets):
        with self.db() as db:
            db.execute('''INSERT INTO reply_budgets (id, instant, balanced, extended)
                          VALUES (1, :instant, :balanced, :extended)
                          ON CONFLICT(id) DO UPDATE SET instant=excluded.instant,
                              balanced=excluded.balanced, extended=excluded.extended''', budgets)

    def chat(self, chat_id):
        with self.db() as db:
            row=db.execute('SELECT * FROM chats WHERE id=?',(chat_id,)).fetchone()
        if not row: raise KeyError('Chat not found')
        return dict(row,temporary=self.memory)

    def create(self,project_id=None):
        chat=dict(id=ident(),title='New chat',created=time.time(),updated=time.time(),project_id=project_id)
        with self.db() as db:
            self._check_project(db,project_id)
            db.execute('INSERT INTO chats VALUES(:id,:title,:created,:updated,:project_id)',chat)
        return dict(chat,temporary=self.memory)

    def close(self):
        if self._anchor:
            self._anchor.close();self._anchor=None

    def rename(self, chat_id, title):
        self.chat(chat_id);title=str(title).strip()[:100]
        if not title: raise ValueError('Give this chat a name')
        with self.db() as db: db.execute('UPDATE chats SET title=?,updated=? WHERE id=?',(title,time.time(),chat_id))

    def discard_empty(self, chat_id):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('''SELECT 1 FROM chats WHERE id=? AND NOT EXISTS (
                SELECT 1 FROM messages WHERE chat_id=?)''',(chat_id,chat_id)).fetchone():
                return False
            copies=db.execute('''SELECT a.path FROM attachments a WHERE a.chat_id=? AND NOT EXISTS (
                SELECT 1 FROM attachments other WHERE other.path=a.path AND other.chat_id<>a.chat_id)''',(chat_id,)).fetchall()
            for copy in copies:
                path=Path(copy['path'])
                if path.parent.resolve()==self.uploads and not path.is_symlink():
                    path.with_suffix(path.suffix+'.parts.json').unlink(missing_ok=True)
                    path.unlink(missing_ok=True)
            db.execute('DELETE FROM chats WHERE id=?',(chat_id,))
            return True

    def delete(self, chat_id, legacy_image_folder=None):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM chats WHERE id=?',(chat_id,)).fetchone():
                raise KeyError('Chat not found')
            if self.memory:
                for row in db.execute('SELECT path FROM attachments WHERE chat_id=?',(chat_id,)):
                    path=Path(row['path'])
                    if path.parent.resolve()==self.uploads.resolve():
                        path.with_suffix(path.suffix+'.parts.json').unlink(missing_ok=True)
                        path.unlink(missing_ok=True)
                for path in self.speech.glob(chat_id+'-*.wav'):
                    path.unlink(missing_ok=True)
                db.execute('DELETE FROM chats WHERE id=?',(chat_id,))
                return
            images=db.execute("""SELECT a.path, e.path AS exported
                FROM attachments a LEFT JOIN image_exports e ON e.attachment_id=a.id
                WHERE a.chat_id=? AND a.kind='image' AND a.mime='image/png'
                    AND a.name='Generated image.png' AND a.note=''
                    AND NOT EXISTS (SELECT 1 FROM attachments other
                                    WHERE other.path=a.path AND other.chat_id<>a.chat_id)""",(chat_id,)).fetchall()
            uploads=self.uploads.resolve()
            for image in images:
                path=Path(image['path'])
                if path.parent.resolve()!=uploads or path.suffix.lower()!='.png' or path.is_symlink():
                    continue
                export_name='V6-'+path.name
                if image['exported']:
                    export=Path(image['exported'])
                    if export.name==export_name and export.resolve()==export:
                        export.unlink(missing_ok=True)
                elif legacy_image_folder:
                    export=Path(legacy_image_folder)/export_name
                    if export.is_file() and not export.is_symlink() and path.is_file() and cmp(path,export,shallow=False):
                        export.unlink()
                path.with_suffix('.png.parts.json').unlink(missing_ok=True)
                path.unlink(missing_ok=True)
            db.execute('DELETE FROM chats WHERE id=?',(chat_id,))

    def attachment(self, attachment_id, chat_id=None, private=False):
        with self.db() as db: row=db.execute('SELECT * FROM attachments WHERE id=?',(attachment_id,)).fetchone()
        if not row or (chat_id is not None and row['chat_id']!=chat_id): raise KeyError('Attachment not found in this chat')
        result=dict(row)
        if not private: result.pop('path')
        result['url']='/api/attachments/'+result['id']
        if result['kind']=='video': result['preview_url']=result['url']+'/preview'
        return result

    def attach(self, chat_id, name, kind, mime, path, size, note, export=None):
        self.chat(chat_id);key=ident()
        with self.db() as db:
            db.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?,?,?)',
                       (key,chat_id,name,kind,mime,str(path),size,note))
            if export:
                db.execute('INSERT INTO image_exports VALUES(?,?)',(key,str(export.resolve())))
        return self.attachment(key)

    def messages(self, chat_id):
        self.chat(chat_id)
        with self.db() as db:
            rows=db.execute('''SELECT m.*, f.rating AS rating FROM messages m
                LEFT JOIN reply_feedback f ON f.message_id=m.id
                WHERE m.chat_id=? ORDER BY m.created,m.rowid''',(chat_id,)).fetchall()
        result=[]
        for row in rows:
            item=dict(row);item['attachments']=[self.attachment(key,chat_id) for key in json.loads(item['attachments'])]
            result.append(item)
        return result

    def rate_reply(self,chat_id,message_id,rating):
        with self.db() as db:
            row=db.execute("""SELECT rowid,created FROM messages
                WHERE id=? AND chat_id=? AND role='assistant' AND status='complete'""",
                (message_id,chat_id)).fetchone()
            if row is None:raise KeyError('Completed reply not found')
            if rating is None:
                db.execute('DELETE FROM reply_feedback WHERE message_id=?',(message_id,))
            else:
                from .idle_learning import feedback_family
                prompt=db.execute("""SELECT text FROM messages WHERE chat_id=? AND role='user'
                    AND (created,rowid)<(?,?) ORDER BY created DESC,rowid DESC LIMIT 1""",
                    (chat_id,row['created'],row['rowid'])).fetchone()
                family=feedback_family(prompt['text'] if prompt else '')
                db.execute('''INSERT INTO reply_feedback VALUES(?,?,?) ON CONFLICT(message_id)
                    DO UPDATE SET rating=excluded.rating,family=excluded.family''',(message_id,rating,family))
        return {'rating':rating}

    def feedback_scores(self):
        with self.db() as db:
            return {row['family']:row['score'] for row in db.execute('''
                SELECT family,SUM(CASE WHEN rating=-1 THEN 2 ELSE -1 END) AS score
                FROM (SELECT f.* FROM reply_feedback f JOIN messages m ON m.id=f.message_id
                      ORDER BY m.created DESC LIMIT 100) GROUP BY family''')}

    def add(self, chat_id, role, text, attachments=(), status='complete'):
        self.chat(chat_id)
        for key in attachments: self.attachment(key,chat_id)
        key=ident();now=time.time()
        with self.db() as db:
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',(key,chat_id,role,text,json.dumps(list(attachments)),status,now))
            db.execute('UPDATE chats SET updated=? WHERE id=?',(now,chat_id))
            if role=='user':
                title=' '.join(text.split())[:52] or 'Media conversation'
                db.execute("UPDATE chats SET title=? WHERE id=? AND title='New chat'",(title,chat_id))
        return key

    def finish(self, key, text, status='complete'):
        with self.db() as db: db.execute('UPDATE messages SET text=?,status=? WHERE id=?',(text,status,key))

    def add_image_exchange(self, chat_id, prompt, reference, image, started):
        user_id, assistant_id = ident(), ident()
        with self.db() as db:
            db.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',(
                (user_id,chat_id,'user',prompt,json.dumps([reference] if reference else []),'complete',started),
                (assistant_id,chat_id,'assistant','',json.dumps([image]),'complete',started),
            ))
            db.execute('UPDATE chats SET updated=? WHERE id=?',(time.time(),chat_id))
            db.execute("UPDATE chats SET title=? WHERE id=? AND title='New chat'",(' '.join(prompt.split())[:52],chat_id))
        return user_id, assistant_id

    def revise_prompt(self, chat_id, message_id, text):
        with self.db() as db:
            target=db.execute("SELECT created,rowid FROM messages WHERE chat_id=? AND id=? AND role='user'",
                              (chat_id,message_id)).fetchone()
            if target is None:
                raise KeyError('Prompt not found')
            later=db.execute('SELECT id FROM messages WHERE chat_id=? AND (created,rowid)>(?,?)',
                             (chat_id,target['created'],target['rowid'])).fetchall()
            ids=[row['id'] for row in later]
            db.executemany('DELETE FROM task_runs WHERE chat_id=? AND message_id=?',
                           ((chat_id,key) for key in ids))
            db.executemany('DELETE FROM messages WHERE chat_id=? AND id=?',
                           ((chat_id,key) for key in ids))
            db.execute('UPDATE messages SET text=? WHERE id=?',(text,message_id))
            db.execute('UPDATE chats SET updated=? WHERE id=?',(time.time(),chat_id))
            db.execute('DELETE FROM project_notes WHERE chat_id=?',(chat_id,))
        return set(ids)


class SessionStore:
    """Route saved chats to disk and temporary transcripts to session RAM."""
    def __init__(self,root):
        self.saved=Store(root)
        self.scratch=tempfile.TemporaryDirectory(prefix='v6-temporary-')
        self.temporary=Store(self.scratch.name,memory=True)
    def __getattr__(self,name): return getattr(self.saved,name)
    def for_chat(self,key):
        for target in (self.saved,self.temporary):
            try: target.chat(key);return target
            except KeyError: pass
        raise KeyError('Chat not found')
    def create(self,temporary=False,project_id=None): return (self.temporary if temporary else self.saved).create(project_id)
    def chat(self,key): return self.for_chat(key).chat(key)
    def messages(self,key): return self.for_chat(key).messages(key)
    def rename(self,key,title): return self.for_chat(key).rename(key,title)
    def delete(self,key,**kwargs): return self.for_chat(key).delete(key,**kwargs)
    def promote(self,key):
        if self.for_chat(key) is self.saved:
            return self.saved.chat(key)
        copied=[]
        with self.temporary.db() as source:
            source.execute('BEGIN IMMEDIATE')
            chat=source.execute('SELECT * FROM chats WHERE id=?',(key,)).fetchone()
            if chat is None:
                raise KeyError('Chat not found')
            messages=source.execute('SELECT * FROM messages WHERE chat_id=? ORDER BY rowid',(key,)).fetchall()
            attachments=source.execute('SELECT * FROM attachments WHERE chat_id=?',(key,)).fetchall()
            try:
                with self.saved.db() as destination:
                    destination.execute('INSERT INTO chats(id,title,created,updated) VALUES(?,?,?,?)',
                                        (key,chat['title'],chat['created'],time.time()))
                    for item in attachments:
                        original=Path(item['path']).resolve()
                        if original.parent!=self.temporary.uploads:
                            raise OSError('Attachment is outside session storage')
                        target=self.saved.uploads/(ident()+original.suffix)
                        copied.append(target)
                        shutil.copyfile(original,target)
                        parts=original.with_suffix(original.suffix+'.parts.json')
                        if parts.is_file():
                            target_parts=target.with_suffix(target.suffix+'.parts.json')
                            copied.append(target_parts)
                            shutil.copyfile(parts,target_parts)
                        destination.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?,?,?)',
                            (item['id'],key,item['name'],item['kind'],item['mime'],str(target),item['size'],item['note']))
                    destination.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',messages)
                    feedback=source.execute('''SELECT f.* FROM reply_feedback f JOIN messages m
                        ON m.id=f.message_id WHERE m.chat_id=?''',(key,)).fetchall()
                    destination.executemany('INSERT INTO reply_feedback VALUES(?,?,?)',feedback)
                    rows=source.execute('SELECT * FROM task_runs WHERE chat_id=?',(key,)).fetchall()
                    destination.executemany('INSERT INTO task_runs VALUES(?,?,?,?)',rows)
            except Exception:
                for path in copied:
                    path.unlink(missing_ok=True)
                raise
            source.execute('DELETE FROM chats WHERE id=?',(key,))
        return self.saved.chat(key)
    def add(self,key,*args,**kwargs): return self.for_chat(key).add(key,*args,**kwargs)
    def attach(self,key,*args,**kwargs): return self.for_chat(key).attach(key,*args,**kwargs)
    def attachment(self,key,chat_id=None,private=False):
        if chat_id is not None: return self.for_chat(chat_id).attachment(key,chat_id,private)
        for target in (self.saved,self.temporary):
            try: return target.attachment(key,private=private)
            except KeyError: pass
        raise KeyError('Attachment not found')
    def finish(self,key,text,status='complete'):
        for target in (self.saved,self.temporary):
            with target.db() as db:
                found=db.execute('SELECT 1 FROM messages WHERE id=?',(key,)).fetchone()
            if found: return target.finish(key,text,status)
        raise KeyError('Message not found')
    def close(self):
        scratch=Path(self.scratch.name).resolve()
        if scratch.parent!=Path(tempfile.gettempdir()).resolve() or not scratch.name.startswith('v6-temporary-'):
            raise RuntimeError('Temporary storage cleanup target does not match its owned scratch directory')
        self.temporary.close();self.scratch.cleanup();self.saved.close()
