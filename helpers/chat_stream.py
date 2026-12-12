"""Incremental internal-channel redaction for conversation-only streaming."""

import re


def fenced_code_preview(text):
    """Extract source code from display text that has already had internal channels removed."""
    fragments=text.split('```')
    for fragment in reversed(fragments[1::2]):
        language, newline, code=fragment.partition('\n')
        if not newline or not re.fullmatch(r'[a-zA-Z][\w+#.-]{0,24}',language.strip()):
            continue
        if language.strip().lower() in ('json','jsonl','xml','yaml','yml','tool','tool_call'):
            continue
        if code.strip():
            return code[-4000:]
    return ''


class VisibleChatStream:
    STARTS={'<think>':'thought','<thought>':'thought','<|channel>thought':'thought',
            '<|channel>think':'thought','<|tool_call>':'tool','<<TOOL:':'tool'}
    ENDS={'thought':('</think>','</thought>','<channel|>','<|thought_end|>'),
          'tool':('<tool_call|>','<<END_TOOL>>')}
    def __init__(self,allow_tool_blocks=False):
        self.buffer='';self.hidden=None
        self.starts={tag:kind for tag,kind in self.STARTS.items() if not (allow_tool_blocks and kind=='tool')}
    def feed(self,text):
        if text is None: return ''
        self.buffer+=text;result=''
        while self.buffer:
            markers=self.ENDS[self.hidden] if self.hidden else tuple(self.starts)
            lowered=self.buffer.lower()
            matches=[(lowered.find(tag.lower()),tag) for tag in markers if tag.lower() in lowered]
            if matches:
                index,tag=min(matches)
                if not self.hidden: result+=self.buffer[:index]
                self.buffer=self.buffer[index+len(tag):]
                self.hidden=None if self.hidden else self.starts[tag]
                continue
            # Hold only a suffix that might be the start of a split control token.
            keep=max((n for tag in markers for n in range(1,len(tag)) if lowered.endswith(tag[:n].lower())),default=0)
            ready=self.buffer[:-keep] if keep else self.buffer
            if not self.hidden: result+=ready
            self.buffer=self.buffer[-keep:] if keep else ''
            break
        return result
    def finish(self):
        # A partial control token or unclosed internal channel is not user text.
        result='' if self.hidden or any(tag.lower().startswith(self.buffer.lower()) for tag in self.starts) else self.buffer
        self.buffer='';return result
