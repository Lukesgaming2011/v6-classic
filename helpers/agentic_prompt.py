"""Attach available tool contracts while preserving a caller's system policy."""


def prepare_tool_messages(messages, builder, registry, query, router=None, memory=None, *, widen=False):
    if not builder or not registry:
        return False
    has_system = bool(messages and messages[0].get('role') == 'system'
                      and not messages[0].get('_v6_dynamic_context'))
    if hasattr(builder, 'build_base_system_prompt') and hasattr(builder, 'build_turn_tool_context'):
        if not has_system:
            messages.insert(0, {'role':'system', 'content':builder.build_base_system_prompt(memory_helpers=memory)})
        # Rebuild only our tool catalog, preserving memory and other dynamic context.
        messages[:] = [m for m in messages if not m.get('_v6_tool_context')]
        import os
        typed = os.environ.get('V6_TYPED_REASONING','').lower() in ('1','true','yes')
        scoped = registry
        if not widen and not typed and hasattr(builder, 'scoped_tool_registry'):
            scoped = builder.scoped_tool_registry(registry, query)
        narrow = scoped.keys() != registry.keys()
        compact = not (widen or narrow or typed) and has_system and hasattr(builder,'build_compact_tool_context')
        build=builder.build_compact_tool_context if compact else builder.build_turn_tool_context
        content = build(registered_tools=scoped, user_query=query, intent_router=None if narrow or widen else router)
        if content:
            index = next((i for i in range(len(messages)-1,-1,-1) if messages[i].get('role')=='user'),len(messages))
            catalog = {'role':'system','content':content, '_v6_dynamic_context':True,'_v6_tool_context':True}
            if narrow:
                catalog['_v6_scoped_tools'] = tuple(scoped)
                catalog['content'] += '\nIf an available capability is missing, request <<TOOL:expand_tool_catalog>> {} <<END_TOOL>> before taking action.'
            messages.insert(index, catalog)
    elif not has_system:
        messages.insert(0, {'role':'system','content':builder.build_system_prompt(
            registry,user_query=query,intent_router=router,memory_helpers=memory)})
    else:
        # Legacy builders cannot separate their policy and schemas. Show schemas
        # directly without replacing or repeating their full system policy.
        import json
        contracts={name:{k:tool[k] for k in ('description','arguments') if k in tool}
                   for name,tool in registry.items()}
        messages[:] = [m for m in messages if not m.get('_v6_tool_context')]
        index=next((i for i in range(len(messages)-1,-1,-1) if messages[i].get('role')=='user'),len(messages))
        messages.insert(index,{'role':'system','content':'Available tools: '+json.dumps(contracts),
                               '_v6_dynamic_context':True,'_v6_tool_context':True})
    return True


def parse_catalog_calls(messages, reply, registry, parse, user_query=None):
    from helpers.tool_executor import resolve_tool_alias

    scoped = next((m.get('_v6_scoped_tools') for m in messages if m.get('_v6_tool_context')), None)
    if scoped:
        registry = {**registry, 'expand_tool_catalog': {'description': 'Show the full tool catalog', 'arguments': ''}}
    calls = parse(reply, registry, user_query=user_query)
    resolved = (resolve_tool_alias(name, args, registry)[0] for name, args in calls)
    expand = bool(scoped and any(name in registry and name not in scoped for name in resolved))
    return calls, expand
