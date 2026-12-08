with open('settings.html', 'r', encoding='utf-8', errors='ignore') as f:
    text = f.read()

import re

print("=== Checking status-dialog-modal in HTML ===")
m = re.search(r'<div id="status-dialog-modal"[\s\S]*?</div>\s*</div>\s*</div>', text)
if m:
    print(m.group(0)[:400])
else:
    print("status-dialog-modal div NOT found!")

print("\n=== Checking sync-status-btn in HTML ===")
m2 = re.search(r'<button id="sync-status-btn"[\s\S]*?</button>', text)
if m2:
    print(m2.group(0))
else:
    print("sync-status-btn NOT found!")
