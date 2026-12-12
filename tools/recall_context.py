"""Retrieve exact original conversation evidence after context compaction."""
import json
from helpers.context_matrix import default_store

name='recall_context'
description='Search archived conversation turns or read the original text behind a context-matrix source reference.'
arguments='''session_id: Session ID from the context matrix.
  action: search or read.
  query: Search terms for search.
  source_id: Source ID for read.
  offset: Optional character offset for reading long text.
  limit: Optional character count, maximum 6000.'''

def execute(args):
    session=args.get('session_id','')
    if not session:return 'Error: session_id from the context matrix is required.'
    store=default_store()
    action=args.get('action','search')
    if action=='search':
        return json.dumps(store.search(session,str(args.get('query','')),limit=6),ensure_ascii=False)
    if action=='read':
        message=store.read(str(args.get('source_id','')),session)
        if message is None:return 'Error: No source found in this session.'
        from helpers.context_matrix import text_of
        text=text_of(message)
        offset=max(0,int(args.get('offset',0)))
        limit=min(6000,max(1,int(args.get('limit',3000))))
        media=message.get('content')
        return json.dumps({'source_id':args['source_id'],'origin':message.get('role'),
            'text':text[offset:offset+limit],'total_characters':len(text),'offset':offset,
            'next_offset':offset+limit if offset+limit<len(text) else None,
            'attachments_archived':isinstance(media,list) and any(
                'image_url' in item or 'audio_url' in item for item in media if isinstance(item,dict))},ensure_ascii=False)
    return 'Error: action must be search or read.'
