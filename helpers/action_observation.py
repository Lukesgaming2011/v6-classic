"""Request-local observation barriers and tool-mediated artifact verification.

No direct filesystem access: the caller's runner retains authority over paths.
Read-back proves persistence/consistency with submitted changes, not correctness
against an arbitrary user's objective. The model must review the observations.
"""
import json
import os
import ntpath
import re
from decimal import Decimal, InvalidOperation

from helpers.tool_executor import cap_tool_output, is_read_only_tool_call, resolve_tool_alias
from helpers.tool_outcomes import tool_result_is_error
from helpers.artifact_constraints import ArtifactConstraints
from helpers.response_contract import ResponseContract

DIRECTIVE = """[Runtime execution contract: READ -> OBSERVE -> ACT -> VERIFY]
Request evidence first, then end your response and wait for the actual tool observation. Never invent file contents or tool results. Independent file reads may share one response. Directory exploration must wait for each listing. Do not emit dependent writes, edits, moves, or deletes in the same response as their input reads.
After observing evidence, issue a focused action. Only one state-changing action is accepted per response. The runtime reads changed files back through the same tools. Inspect that actual content against the full user request; fix mistakes with tools before claiming success. A successful write or read-back proves persistence, not semantic correctness. Your prose must describe the saved artifact, not a different imagined answer. If a task cannot be completed or verified, report the obstacle.
Use a JSON argument object inside the tool block when exact whitespace matters, for example {"action":"write","path":"note.txt","content":"hello\\n"}. Do not put literal backslash-n sequences in a plain-text content block expecting them to become newlines.
"""


def _key(path):
    # This application runs on Windows. Do not lowercase contents, only paths.
    return ntpath.normcase(ntpath.normpath(str(path or '.').strip().strip('"\'')))


def _json(value):
    if isinstance(value, dict):
        return value
    try:
        decoded, _ = json.JSONDecoder().raw_decode(str(value).strip())
        return decoded if isinstance(decoded, dict) else None
    except (ValueError, TypeError):
        return None


def absent(result):
    data = _json(result)
    if data and data.get('error_type') == 'FileNotFoundError':
        return True
    text = str(result)
    return tool_result_is_error(result) and bool(re.search(r'does not exist|no such file|file not found', text, re.I))


def read_content(result):
    if tool_result_is_error(result):
        return None
    data = _json(result)
    if data and isinstance(data.get('content'), str) and ('path' in data or 'total_lines' in data):
        if data.get('next_offset') is not None:
            return None
        return data['content']
    text = str(result)
    if '[WARNING: File truncated.' in text:
        return None
    return text


def format_error(path, content):
    """Trusted format checks, never hidden task answers or model self-grades."""
    if content is not None and ntpath.splitext(str(path))[1].lower() == '.json':
        try:
            json.loads(content)
        except (TypeError, ValueError) as exc:
            return 'Invalid JSON: ' + str(exc)
    return ''


def calls_for_history(calls):
    """Store executed requests only; discard speculative observations/prose."""
    return '\n'.join('<<TOOL:' + name + '>>\n' + json.dumps(args, ensure_ascii=False) + '\n<<END_TOOL>>'
                     for name, args in calls)


class ActionObservationGuard:
    def __init__(self, registered=None):
        self.registered = registered or {}
        self.observed = {}
        self.pending = {}
        self.deferred = False
        self.notice = ''
        self.final_retries = 0
        self.mutation_seen=False
        self.constraints = ArtifactConstraints()
        self.csv_sources = set()
        self.response_contract = ResponseContract()
        self.force_final_json = False
        self.repair_tool_format = False
        self.calculated_number = None
        self.require_calculation = False
        self.calculation_retry = False
        self.structured_result = None
        self.structured_wire = False
        self.desktop_save = None
        self.verified_destinations = set()
        self.verified_file_actions = {}
        from helpers.desktop_contract import DesktopContract
        self.desktop=DesktopContract()

    def install(self, messages):
        messages[:] = [m for m in messages if not m.get('_v6_action_guard')]
        index = next((i for i in range(len(messages)-1, -1, -1) if messages[i].get('role') == 'user'), len(messages))
        query = messages[index].get('content', '') if index < len(messages) else ''
        if isinstance(query, list):
            query = ' '.join(p.get('text', '') for p in query if isinstance(p, dict))
        from helpers.coding_workflow import desktop_directory, wants_desktop_file
        self.desktop_save=desktop_directory() if wants_desktop_file(query) else None
        if self.desktop_save:
            messages.insert(index, {'role':'system','_v6_action_guard':True,'content':
                f'The requested destination is the Desktop folder {str(self.desktop_save)!r}. '
                'Use file_management with action write, an absolute path inside that folder, and complete source as content. '
                'Desktop controls cannot write files. Wait for the runtime read-back before reporting the file saved.'})
            index += 1
        if 'control_desktop' in self.registered or 'control_browser' in self.registered:self.desktop.install(query,messages[:index])
        self.constraints = ArtifactConstraints(query)
        self.response_contract = ResponseContract(query)
        advanced = os.environ.get('V6_TYPED_REASONING','').lower() in ('1','true','yes')
        self.structured_wire = bool(advanced and 'reasoning_check' in self.registered and self.response_contract.kind)
        self.require_calculation = ('calculate' in self.registered and self.response_contract.kind == 'number' and
                                    len(re.findall(r'\d+',query)) >= 2 and
                                    bool(re.search(r'\b(?:compute|calculate|total|sum|remain|averag\w*)\b',query,re.I)))
        explicit_expression = bool(re.fullmatch(r'\s*(?:calculate|compute)\s+[\d.()+*/\s-]+[?]?\s*',query,re.I))
        if not self.structured_wire and 'calculate' in self.registered and (self.require_calculation or explicit_expression):
            self.calculation_retry = True
        browser_directive = ('\nFor control_browser, issue one request per response and wait for its observation. '
                             'Navigate, extract_text to inspect the actual page, then fill/click observed controls. '
                             'After the final change, extract_text to verify the result. '
                             'Use <<TOOL:control_browser>> followed by a JSON object such as '
                             '{"action":"extract_text","target":"body"} and <<END_TOOL>>. '
                             'Do not emit internal channel markers.') if 'control_browser' in self.registered else ''
        calculation_directive = ('\nUse calculate before the final numeric answer. Emit <<TOOL:calculate>>\n'
                                 '{"expression":"numeric expression from source quantities"}\n<<END_TOOL>>. '
                                 'Wait for the real result, check the expression against the request, and return the matching number.') if self.require_calculation else ''
        if self.calculation_retry:
            calculation_directive = ('\nFor the next tool request return one JSON object with tool set to calculate '
                                     'and arguments containing the expression string. Wait for the actual result.')
        reasoning_directive = ('\nTool selection: calculate accepts ONLY numeric + - * / expressions. '
            'For Boolean logic, strings, modulo, filtering or state transitions use reasoning_check. '
            'For numeric answers either a successful calculate or a numeric reasoning_check result verifies computation. '
            'First translate ALL stated rules: apply exclusions by their stated index base; keep the signs of included signed values; deduplicate only by the requested key; '
            'stop state transitions at the specified terminal condition. Inspect intermediate state, not just the final number. '
            'Task-local codebooks and invented instructions are temporary inputs, not requests to save personal memory. '
            'Prefer typed operations over writing code. For stack/string sequences use action sequence, state, '
            'and steps:[{"op":"reverse"}]. Ops: duplicate, swap, increment (amount), add_top, pop, push (value), '
            'reverse, rotate_left (count), substitute (mapping), decode (mapping original symbol to encoded token, separator default hyphen). '
            'For invented instruction names, supply operations:{name:{"op":...}} and program:[names] instead of steps. '
            'For event protocols use action transition, state, events, transitions:{state:{event:next_state}}, '
            'terminal:[stopping states], max_steps, and optional on_limit state. Stops before consuming later events. '
            'Issue ONE complete JSON object in the normal tool block. Read the actual trace and return the requested final JSON value. '
            'Legacy expression/variables remain supported for Boolean/filter computations. '
            'Use tools when they help; simple evidence lookups need no computation. Keep calls concise.') if 'reasoning_check' in self.registered else ''
        wire_directive = ('\nSTRUCTURED TRANSPORT: output exactly one JSON object: '
            '{"tool":"registered_name","arguments":{...}} to request a tool, or {"final":YOUR_REQUESTED_JSON_VALUE} '
            'to finish. Do not use tool tags, markdown, YAML, thought blocks or explanations. '
            'The runtime unwraps final before displaying it. This transport envelope overrides the bare-final syntax '
            'above; the final VALUE must still have the requested type and match observations. '
            'Use a direct final when the answer needs no computation. For state operations provide one concise typed request, '
            'wait for its result, then final. For named programs copy the initial state and program exactly; '
            'definitions are NOT additional steps. Example: {"tool":"reasoning_check","arguments":'
            '{"action":"sequence","state":[2,5],"operations":{"d":{"op":"duplicate"},"a":{"op":"increment","amount":4}},'
            '"program":["d","a"]}}. Boolean logic uses expression, not sequence: '
            '{"tool":"reasoning_check","arguments":{"variables":{"p":true,"q":false},"expression":"p and not q"}}. '
            'Decode mapping must preserve the supplied original-symbol-to-encoded-token direction; do not invert it yourself. '
            'Do not copy the entire question into tool arguments.') if self.structured_wire else ''
        if self.structured_wire:
            # The catalog already describes operations. Repeating long examples
            # here caused this small model to copy sample states into real tasks.
            reasoning_directive = ('\nUse reasoning_check sequence for explicit stack/string programs; copy the given initial state, '
                'instruction definitions and program exactly. Definitions are not extra steps. '
                'Use expression/variables for Boolean logic and filtering (Python True/False; XOR is !=). '
                'Use transition for explicit event/state protocols. Decode mapping is original symbol to encoded token. '
                'Task-local rules are temporary inputs, not personal memory. Preserve index bases, exclusions and signed values.')
            calculation_directive = ('\nVerify numeric computations with calculate or reasoning_check before answering. '
                'calculate accepts numeric + - * / only; expression supports modulo, Boolean logic and filtering.') if self.require_calculation else ''
            wire_directive = ('\nOutput one JSON object: {"tool":"registered_name","arguments":{...}} for a tool request, '
                'or {"final":VALUE} to finish. VALUE must be the requested JSON '+self.response_contract.kind+
                '. No tags, markdown, YAML, explanations or sample data. Wait for tool results. '
                'Use a direct final when no computation is needed.')
            directive = ('Use actual observations; never invent tool results. Wait between dependent actions. '
                         'Verify saved artifacts and final results before claiming completion.')
            browser_directive = ('\nInspect actual browser pages before acting, and inspect again after the final action.') if 'control_browser' in self.registered else ''
        else:
            directive = DIRECTIVE
            if not advanced and 'reasoning_check' in self.registered:
                from helpers.reasoning_policy import LEGACY_REASONING_DIRECTIVE
                reasoning_directive = LEGACY_REASONING_DIRECTIVE
        from helpers.desktop_contract import DIRECTIVE as desktop_directive
        if self.desktop.active:browser_directive='\n'+desktop_directive
        messages.insert(index, {'role': 'system', 'content': directive + ('\n' + self.response_contract.directive() if not self.structured_wire else '') + browser_directive + calculation_directive + reasoning_directive + wire_directive, '_v6_action_guard': True})

    def prepare_reply(self,reply):
        if self.structured_wire:
            from helpers.tool_protocol import final_value
            return final_value(reply)
        return reply,False

    def constrained_tool_call(self, reply):
        if not (self.structured_wire or self.repair_tool_format or self.calculation_retry):
            return None
        from helpers.tool_protocol import parse_call
        registered = {'calculate': self.registered['calculate']} if self.calculation_retry else self.registered
        return parse_call(reply, registered)

    def select(self, calls):
        self.repair_tool_format = False
        self.force_final_json = False
        self.calculation_retry = False
        self.notice = ''
        if not calls:
            return []
        unique_calls = []
        seen = set()
        for name, args in calls:
            call = resolve_tool_alias(name, args, self.registered)
            signature = json.dumps(call, sort_keys=True, ensure_ascii=False)
            if signature not in seen:
                seen.add(signature)
                unique_calls.append(call)
        calls = unique_calls
        calls,desktop_notice=self.desktop.select(calls,self.registered)
        if desktop_notice:
            self.deferred=not desktop_notice.startswith(('The failed action','Using the newly observed'))
            self.notice=desktop_notice;return calls
        # Unknown/non-file tool contracts keep their existing execution policy.
        # A file evidence barrier also prevents dependent non-file commands from
        # being carried out from the same speculative response.
        if not any(n in ('file_management','control_browser','calculate','reasoning_check') for n, _ in calls):
            self.deferred = False
            return calls
        name, args = calls[0]
        selected = [calls[0]]
        # Only adjacent file reads have a clear independent-input contract.
        if name == 'file_management' and isinstance(args, dict) and args.get('action') == 'read':
            for n, a in calls[1:]:
                if n != 'file_management' or not isinstance(a, dict) or a.get('action') != 'read':
                    break
                selected.append((n, a))
        elif is_read_only_tool_call(name, args, self.registered) and name != 'file_management':
            for n, a in calls[1:]:
                if n == 'file_management' or not is_read_only_tool_call(n, a, self.registered):
                    break
                selected.append((n, a))
        # Existing-file mutations must be generated after inspecting the source.
        if name == 'file_management' and isinstance(args, dict) and args.get('action') in ('edit', 'move', 'delete'):
            if args.get('path') and _key(args['path']) not in self.observed:
                selected = [('file_management', {'action': 'read', 'path': args['path'], 'limit': 100, 'include_metadata': True})]
                self.notice = 'The proposed mutation was not executed. Inspect this source observation, then regenerate the action.'
        self.deferred = len(selected) != len(calls) or bool(self.notice)
        if self.deferred and not self.notice:
            self.notice = ('Later requests and speculative results from that response were discarded, not queued. '
                           'Use the actual observations below to regenerate the next action for the full user request.')
        return selected

    def observe(self, calls, results, runner):
        """Track real reads, verify successful file actions, return extra feedback."""
        feedback = []
        for (name, args), result in zip(calls, results):
            if not tool_result_is_error(result) and not is_read_only_tool_call(name,args,self.registered):self.mutation_seen=True
            self.desktop.observe(name,args,result,self.registered)
            if not tool_result_is_error(result):
                self.final_retries = 0
            if name in ('calculate', 'reasoning_check'):
                self.calculated_number = None
                self.structured_result = None
                data = _json(result)
                if (name == 'reasoning_check' and isinstance(args,dict) and args.get('action')=='sequence'
                        and data and data.get('status')=='success' and isinstance(data.get('result'),(list,str))):
                    self.structured_result = data['result']
                if data and data.get('status') == 'success' and (name == 'calculate' or type(data.get('result')) in (int,float)):
                    try:
                        number = Decimal(str(data['result']))
                        if number.is_finite():self.calculated_number = number
                    except (ValueError,TypeError,InvalidOperation,KeyError):pass
            if name != 'file_management' or not isinstance(args, dict) or not args.get('path'):
                continue
            path, action = args['path'], args.get('action')
            key = _key(path)
            if action == 'read':
                if ntpath.splitext(str(path))[1].lower() == '.csv':
                    self.csv_sources.add(path)
                content = read_content(result)
                # A final page is not proof of the entire file's contents.
                if content is not None and str(args.get('offset', 0)) in ('0', ''):
                    self.observed[key] = content
                    if key in self.pending and self.pending[key]['expected'] is not None and content == self.pending[key]['expected'] and not format_error(path, content) and not self.constraints.validate(content, self.csv_sources, runner, path):
                        self.pending.pop(key)
                continue
            if action == 'list' and not tool_result_is_error(result):
                # Inspection allows directory deletion; this does not certify a
                # directory move's contents, which requires a stronger verifier.
                self.observed.setdefault(key, None)
                continue
            if action not in ('write', 'edit', 'move', 'delete'):
                continue
            self.pending[key] = {'path': path, 'expected': None}
            if tool_result_is_error(result):
                feedback.append(f"Action on {path!r} failed; do not claim it completed.")
                continue
            expected = None
            if action == 'write':
                expected = args.get('content', '')
                if not isinstance(expected, str):
                    expected = json.dumps(expected, ensure_ascii=False, indent=2) + '\n'
            elif action == 'edit' and key in self.observed:
                before = self.observed[key]
                search = str(args.get('search', ''))
                if isinstance(before, str) and search and before.count(search) == 1:
                    expected = before.replace(search, str(args.get('replace', '')), 1)
            elif action == 'move':
                expected = self.observed.get(key)
            destination = args.get('destination') if action == 'move' else path
            self.pending[key]['expected'] = expected
            verify_args = {'action': 'read', 'path': destination, 'limit': 100, 'include_metadata': True}
            try:
                actual_result = runner('file_management', verify_args)
            except Exception as exc:
                actual_result = f'Error: Read-back raised {type(exc).__name__}: {exc}'
            actual = read_content(actual_result)
            verified = absent(actual_result) if action == 'delete' else actual is not None and expected is not None and actual == expected
            syntax_error = format_error(destination, actual) if action != 'delete' else ''
            constraint_errors = self.constraints.validate(actual, self.csv_sources, runner, destination) if actual is not None and action != 'delete' and not syntax_error else []
            if actual is not None and action != 'delete':
                from helpers.task_runtime import emit
                emit('artifact_check','File contents match the intended change' if verified else 'File contents could not be matched',
                     path=str(destination),verified=verified)
                if syntax_error:
                    emit('artifact_check','Saved file failed its format check',path=str(destination),verified=False)
                elif self.constraints.active:
                    emit('artifact_check','Saved file checked against request constraints',
                         path=str(destination),verified=not constraint_errors)
            if syntax_error:
                verified = False
            if constraint_errors:
                verified = False
            if action == 'move' and verified:
                try:
                    verified = absent(runner('file_management', {'action': 'read', 'path': path, 'limit': 100, 'include_metadata': True}))
                except Exception:
                    verified = False
            if verified:
                self.pending.pop(key, None)
                self.verified_file_actions[str(destination)] = action
                from helpers.task_runtime import emit
                import hashlib
                evidence = {'sha256': hashlib.sha256(actual.encode('utf-8')).hexdigest()} if isinstance(actual,str) else {}
                read_metadata = _json(actual_result) or {}
                receipt_path = read_metadata.get('absolute_path') or str(destination)
                emit('verified_file','Verified file change',path=receipt_path,action=action,**evidence)
                if action == 'move':
                    self.verified_file_actions[str(path)] = 'moved away'
                    emit('verified_file','Verified file move',path=str(path),action='moved away')
                if action in ('delete', 'move'):
                    self.observed.pop(key, None)
                    self.verified_destinations.discard(key)
                if action != 'delete':
                    self.observed[_key(destination)] = actual
                    self.verified_destinations.add(_key(destination))
            feedback.append('<<ARTIFACT_READ_BACK:' + str(destination) + '>>\n' + cap_tool_output(str(actual_result), max_chars=12000) +
                            '\n<<END_ARTIFACT_READ_BACK>>\n[Persistence check: ' +
                            ('matched submitted action' if verified else 'NOT VERIFIED; inspect and repair or report the obstacle') +
                            '. ' + syntax_error + ' ' + cap_tool_output('\n'.join(constraint_errors), max_chars=6000) +
                            ' Review actual content for correctness against the user request before completing.]')
        if self.notice:
            feedback.insert(0, self.notice)
        return '\n\n'.join(feedback)

    def completion_feedback(self, reply=None, finish_reason=None,runner=None):
        malformed = bool(reply and re.search(r'<<(?:TOOL|END_TOOL)|<\|tool_call|::tool_call|<\|channel>', reply, re.I))
        contract_error = (self.desktop.feedback(reply) or self.response_contract.error(reply)) if reply is not None else ''
        if not contract_error and reply:
            from helpers.artifact_evidence import feedback
            contract_error=feedback(reply,self.observed,self.mutation_seen,runner)
        if not contract_error and self.desktop_save and not any(
                path.startswith(_key(self.desktop_save).rstrip('\\/')+'\\') for path in self.verified_destinations):
            contract_error=('No file was verified on the Desktop. Use file_management to save the requested code '
                            f'under {str(self.desktop_save)!r}, then check the read-back.')
        if (not contract_error and reply is not None and self.structured_result is not None and
                ((self.response_contract.kind=='array' and isinstance(self.structured_result,list)) or
                 (self.response_contract.kind=='string' and isinstance(self.structured_result,str)))):
            if json.loads(reply)!=self.structured_result:
                contract_error = ('The final answer differs from the observed sequence result. Inspect the trace, '
                                  'repair the submitted operations if needed, and return the observed result.')
        if not contract_error and reply is not None and (self.require_calculation or
                (self.response_contract.kind == 'number' and self.calculated_number is not None)):
            if self.calculated_number is None:
                contract_error = 'A successful calculate observation is required before this numeric answer. Use calculate with an expression derived from the original source quantities.'
                self.calculation_retry = True
            elif Decimal(reply) != self.calculated_number:
                contract_error = f'The final number does not match the last successful calculation ({self.calculated_number}). Verify the expression and report its actual result.'
        if self.response_contract.kind and not contract_error:
            malformed = False  # Literal marker strings inside valid JSON are data.
        meaningful = reply
        if reply is not None:
            meaningful = re.sub(r'<(?:thought|think)>.*?</(?:thought|think)>', '', reply, flags=re.S | re.I)
            meaningful = re.sub(r'<\|channel>(?:thought|think).*?<channel\|>', '', meaningful, flags=re.S | re.I)
            meaningful = re.sub(r'<[^>]*>', '', meaningful).strip()
        invalid = meaningful == '' or finish_reason == 'length'
        if not self.pending and not self.deferred and not invalid and not malformed and not contract_error:
            from helpers.task_runtime import emit
            emit('verification','Response completion checks passed',status='passed')
            return ''
        if self.final_retries >= 2:
            return None
        self.final_retries += 1
        if malformed:
            if not self.registered and self.response_contract.kind:
                self.force_final_json = True
                return ('Completion withheld: internal markers are not a final answer. '+
                        (contract_error or self.response_contract.directive()))
            self.repair_tool_format = bool(self.registered)
            names = ', '.join(sorted(self.registered))
            return ('Completion withheld: malformed tool call or internal channel markers were returned; no action was executed from that text. '
                    'Regenerate one complete request using a registered tool (' + names + ') and exactly this format:\n'
                    '<<TOOL:registered_tool_name>>\n{"action":"supported_action","target":"observed target"}\n<<END_TOOL>>\n'
                    'Do not output channel markers or invent a missing tool name. Inspect tool observations before dependent actions.')
        if contract_error:
            self.force_final_json = True
            return 'Completion withheld: ' + contract_error
        if self.pending:
            paths = ', '.join(str(v['path']) for v in self.pending.values())
            return ('Completion withheld: saved changes remain unverified or failed: ' + paths +
                    '. Inspect the actual files and repair them with tools. Do not substitute a correct-looking final answer for fixing an artifact.')
        if invalid:
            return ('Completion withheld: the response was empty, internal markers only, or cut off at the token limit. '
                    'Continue the unfinished task with tools. Give a concise user-facing result only after observing and verifying the real artifacts.')
        return ('Completion withheld: previous dependent requests were discarded before execution. '
                'Review the actual observations and complete the remaining user-requested actions with tools, or clearly report the obstacle.')

    def generation_options(self):
        """Constrain retries only: ordinary turns can still choose tools or prose."""
        if self.structured_wire:
            from helpers.tool_protocol import schema
            return {'response_format':{'type':'json_object','schema':schema(self.response_contract.kind,self.registered)}}
        schema = None
        if self.repair_tool_format:
            arguments = {'type':'object'}
            if set(self.registered)=={'control_browser'}:
                arguments = {'type':'object','properties':{
                    'action':{'type':'string','enum':['navigate','extract_text','extract_tables','fill','click','screenshot','close_browser']},
                    'target':{'type':'string'},'value':{'type':'string'}},'required':['action'],'additionalProperties':False}
            schema = {'type':'object','properties':{'tool':{'type':'string','enum':sorted(self.registered)},
                       'arguments':arguments},'required':['tool','arguments'],'additionalProperties':False}
        elif self.calculation_retry:
            schema = {'type':'object','properties':{'tool':{'type':'string','enum':['calculate']},
                      'arguments':{'type':'object','properties':{'expression':{'type':'string'}},'required':['expression'],'additionalProperties':False}},
                      'required':['tool','arguments'],'additionalProperties':False}
        elif self.force_final_json and self.response_contract.kind and not self.pending:
            schema = {'type':self.response_contract.kind}
            if self.response_contract.kind == 'number' and self.calculated_number is not None:
                number = (int(self.calculated_number) if self.calculated_number == self.calculated_number.to_integral_value()
                          else float(self.calculated_number))
                if Decimal(str(number)) == self.calculated_number:
                    schema['enum'] = [number]
        return {'response_format':{'type':'json_object','schema':schema}} if schema else {}

    @staticmethod
    def incomplete_reply():
        return "I couldn't verify the requested result. The task may be incomplete; the tool observations or response checks describe the remaining obstacle."
