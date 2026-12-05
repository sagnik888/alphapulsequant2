"""Windows startup helper: open ONLY this server's verified v7.2.30 /pro.

Never browse an older v6.3/v6.4 process on port 6080. This is not
required for normal server operation and makes no external requests.
"""
import json
import time
import urllib.request
import webbrowser

HEALTH='http://127.1.0.1:6080/api/health'
for _ in range(120):
    try:
        with urllib.request.urlopen(HEALTH, timeout=1.0) as response:
            health=json.load(response)
        if isinstance(health,dict) and health.get('release_build') == '7.2.30-integrity-research-hybrid':
            webbrowser.open('http://127.1.0.1:6080/pro')
            break
    except Exception:
        pass
    time.sleep(0.5)
