"""
Gemma V6 - Nintendo 3DS HTML & UI Helpers
Provides a responsive, lightweight, retro-futuristic web interface
custom-tailored for the Nintendo 3DS Internet Browser (NetFront NX / WebKit)
and homebrew clients.
"""

def get_3ds_html_page(local_ip, port=8000, history=None):
    if history is None:
        history = [
            {"role": "assistant", "content": "Hello! I am Gemma V6 connected to your Nintendo 3DS. How can I help you today?"}
        ]
    
    # Pre-render initial messages for fallback / initial load
    messages_html = ""
    for msg in history:
        role = msg.get("role", "assistant")
        content = msg.get("content", "").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
        if role == "user":
            messages_html += f'<div class="msg user-msg"><div class="msg-header">&#x1F464; YOU</div><div class="msg-body">{content}</div></div>'
        else:
            messages_html += f'<div class="msg bot-msg"><div class="msg-header">&#x26A1; GEMMA V6</div><div class="msg-body">{content}</div></div>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=320, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>Gemma V6 :: 3DS</title>
    <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: rgba(0,0,0,0); }}
        body {{
            background-color: #0b0d13;
            color: #d1d5db;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", monospace, sans-serif;
            font-size: 13px;
            line-height: 1.4;
            padding: 6px;
            width: 100%;
            max-width: 320px;
            margin: 0 auto;
        }}
        .header {{
            background: linear-gradient(135deg, #131722, #1f2638);
            border: 1px solid #00f0ff;
            border-radius: 6px;
            padding: 8px 10px;
            margin-bottom: 8px;
            text-align: center;
            box-shadow: 0 2px 8px rgba(0, 240, 255, 0.15);
        }}
        .title {{
            font-size: 14px;
            font-weight: bold;
            color: #00f0ff;
            letter-spacing: 1px;
            text-transform: uppercase;
        }}
        .subtitle {{
            font-size: 10px;
            color: #00ff9d;
            margin-top: 2px;
        }}
        #chat-container {{
            background: #11141d;
            border: 1px solid #283046;
            border-radius: 6px;
            padding: 8px;
            min-height: 150px;
            max-height: 300px;
            overflow-y: auto;
            margin-bottom: 8px;
        }}
        .msg {{
            margin-bottom: 8px;
            padding: 6px 8px;
            border-radius: 5px;
            font-size: 12px;
            word-wrap: break-word;
        }}
        .user-msg {{
            background: #1e2433;
            border-left: 3px solid #7952ff;
            color: #ffffff;
        }}
        .bot-msg {{
            background: #142226;
            border-left: 3px solid #00ff9d;
            color: #e5e7eb;
        }}
        .msg-header {{
            font-size: 9px;
            font-weight: bold;
            letter-spacing: 0.5px;
            margin-bottom: 3px;
            opacity: 0.85;
            text-transform: uppercase;
        }}
        .user-msg .msg-header {{ color: #a78bfa; }}
        .bot-msg .msg-header {{ color: #00ff9d; }}
        .status-box {{
            display: none;
            background: #1c1d12;
            border: 1px solid #ffd000;
            color: #ffe066;
            padding: 6px;
            border-radius: 4px;
            font-size: 11px;
            margin-bottom: 8px;
            text-align: center;
        }}
        .quick-chips {{
            display: flex;
            flex-wrap: wrap;
            gap: 4px;
            margin-bottom: 8px;
        }}
        .chip {{
            background: #1b212f;
            border: 1px solid #3b4866;
            color: #93c5fd;
            border-radius: 12px;
            padding: 4px 8px;
            font-size: 10px;
            cursor: pointer;
            text-decoration: none;
            display: inline-block;
        }}
        .chip:active {{
            background: #00f0ff;
            color: #000;
        }}
        .input-form {{
            display: flex;
            flex-direction: column;
            gap: 6px;
        }}
        textarea, input[type="text"] {{
            width: 100%;
            background: #161b26;
            border: 1px solid #384561;
            border-radius: 4px;
            color: #ffffff;
            font-size: 13px;
            padding: 8px;
            resize: none;
            outline: none;
        }}
        textarea:focus, input[type="text"]:focus {{
            border-color: #00f0ff;
        }}
        .btn-send {{
            background: linear-gradient(180deg, #00f0ff, #0099cc);
            color: #050b14;
            font-size: 13px;
            font-weight: bold;
            border: none;
            border-radius: 4px;
            padding: 10px;
            cursor: pointer;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }}
        .btn-send:active {{
            background: #00ff9d;
            color: #000;
        }}
        .btn-clear {{
            background: #232838;
            color: #9ca3af;
            border: 1px solid #3b445c;
            border-radius: 4px;
            padding: 6px;
            font-size: 11px;
            cursor: pointer;
            margin-top: 4px;
            text-align: center;
        }}
        .footer {{
            text-align: center;
            font-size: 9px;
            color: #4b5563;
            margin-top: 10px;
            padding-bottom: 12px;
        }}
    </style>
</head>
<body>
    <div class="header">
        <div class="title">&#x26A1; GEMMA V6 &#x2022; 3DS</div>
        <div class="subtitle">HOST: {local_ip}:{port} | MODEL: gemma-4-12b-it</div>
    </div>

    <div id="chat-container">
        {messages_html}
    </div>

    <div id="status-box" class="status-box">
        &#x23F3; Gemma is thinking...
    </div>

    <div class="quick-chips">
        <span class="chip" onclick="quickFill('What can you do on my 3DS?')">&#x1F3AE; 3DS Info</span>
        <span class="chip" onclick="quickFill('Tell me a fascinating short sci-fi story.')">&#x2728; Story</span>
        <span class="chip" onclick="quickFill('Give me a quick trivia question!')">&#x1F9E0; Trivia</span>
    </div>

    <form id="chat-form" class="input-form" onsubmit="handleSend(event);" method="POST" action="/3ds">
        <input type="text" id="prompt-input" name="prompt" placeholder="Tap here to type prompt..." autocomplete="off" required>
        <button type="submit" id="send-btn" class="btn-send">&#x1F680; TRANSMIT</button>
    </form>
    
    <button type="button" class="btn-clear" onclick="clearChat()">&#x1F5D1;&#xFE0F; Clear Chat Display</button>

    <div class="footer">
        Nintendo 3DS AI Relay &bull; Gemma V6 Local Server
    </div>

    <script>
        var chatHistory = [];
        
        function scrollToBottom() {{
            var container = document.getElementById('chat-container');
            if (container) {{
                container.scrollTop = container.scrollHeight;
            }}
        }}

        function quickFill(text) {{
            var input = document.getElementById('prompt-input');
            if (input) {{
                input.value = text;
                input.focus();
            }}
        }}

        function clearChat() {{
            var container = document.getElementById('chat-container');
            if (container) {{
                container.innerHTML = '<div class="msg bot-msg"><div class="msg-header">&#x26A1; GEMMA V6</div><div class="msg-body">Chat cleared. Ready for your prompt!</div></div>';
            }}
            chatHistory = [];
        }}

        function appendMessage(role, text) {{
            var container = document.getElementById('chat-container');
            if (!container) return;
            var div = document.createElement('div');
            var safeText = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\\n/g, "<br>");
            
            if (role === 'user') {{
                div.className = 'msg user-msg';
                div.innerHTML = '<div class="msg-header">&#x1F464; YOU</div><div class="msg-body">' + safeText + '</div>';
            }} else {{
                div.className = 'msg bot-msg';
                div.innerHTML = '<div class="msg-header">&#x26A1; GEMMA V6</div><div class="msg-body">' + safeText + '</div>';
            }}
            container.appendChild(div);
            scrollToBottom();
        }}

        function handleSend(e) {{
            if (e && e.preventDefault) e.preventDefault();
            var input = document.getElementById('prompt-input');
            var sendBtn = document.getElementById('send-btn');
            var statusBox = document.getElementById('status-box');
            
            if (!input || !input.value || input.value.trim() === '') return false;
            var promptText = input.value.trim();
            input.value = '';
            
            appendMessage('user', promptText);
            chatHistory.push({{role: 'user', content: promptText}});

            if (sendBtn) sendBtn.disabled = true;
            if (statusBox) statusBox.style.display = 'block';
            scrollToBottom();

            var xhr = new XMLHttpRequest();
            xhr.open('POST', '/3ds/chat', true);
            xhr.setRequestHeader('Content-Type', 'application/json;charset=UTF-8');
            
            xhr.onreadystatechange = function() {{
                if (xhr.readyState === 4) {{
                    if (sendBtn) sendBtn.disabled = false;
                    if (statusBox) statusBox.style.display = 'none';
                    
                    if (xhr.status === 200) {{
                        try {{
                            var data = JSON.parse(xhr.responseText);
                            var reply = data.reply || data.content || "No response received.";
                            appendMessage('assistant', reply);
                            chatHistory.push({{role: 'assistant', content: reply}});
                        }} catch (err) {{
                            appendMessage('assistant', xhr.responseText || 'Error parsing response.');
                        }}
                    }} else {{
                        appendMessage('assistant', 'Error connecting to Gemma V6 (HTTP ' + xhr.status + ').');
                    }}
                    scrollToBottom();
                }}
            }};

            xhr.onerror = function() {{
                if (sendBtn) sendBtn.disabled = false;
                if (statusBox) statusBox.style.display = 'none';
                appendMessage('assistant', 'Network connection error. Check Wi-Fi connection to PC.');
                scrollToBottom();
            }};

            var payload = JSON.stringify({{
                prompt: promptText,
                messages: chatHistory
            }});
            
            xhr.send(payload);
            return false;
        }}

        window.onload = function() {{
            scrollToBottom();
        }};
    </script>
</body>
</html>
"""
    return html
