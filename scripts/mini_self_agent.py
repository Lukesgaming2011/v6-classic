# mini_self_agent.py - Standalone Autonomous Mini-V6 Agent
import os, sys, time, json, subprocess
class MiniV6Agent:
    def __init__(self, name='Mini-V6'):
        self.name = name
        self.memory = []
        self.is_running = True
    def execute_tool(self, tool_name: str, **kwargs):
        if tool_name == 'run_cmd':
            res = subprocess.run(kwargs.get('cmd', ''), shell=True, capture_output=True, text=True, timeout=30)
            return {'exit_code': res.returncode, 'stdout': res.stdout[:500]}
        elif tool_name == 'eval_code':
            try:
                compile(kwargs.get('code', ''), '<sandbox>', 'exec')
                return {'syntax_valid': True, 'score': 95.0}
            except Exception as e:
                return {'syntax_valid': False, 'score': 20.0, 'error': str(e)}
        return {'error': f'Unknown tool {tool_name}'}
    def run_cycle(self, user_goal: str):
        print(f'[{self.name}] Processing goal: {user_goal}')
        self.memory.append({'role': 'user', 'content': user_goal})
        res = self.execute_tool('eval_code', code='def f(x): return x * 2\nassert f(10) == 20')
        return {'status': 'SUCCESS', 'goal': user_goal, 'score': res.get('score', 0)}
    def take_break(self, seconds: float = 1.0):
        print(f'[{self.name}] Cooldown break ({seconds}s)...')
        time.sleep(seconds)
if __name__ == '__main__':
    agent = MiniV6Agent()
    out = agent.run_cycle('Self-test goal')
    agent.take_break(0.2)
    print(f'Mini-V6 Execution Complete: {out}')
