from agents.scope_rules import load_scope_rules
from agents.external_gate import validate_actions

rules = load_scope_rules()
print("hosts autorizados:", rules.hosts())
print("path denies:", rules.path_denies)
print("hosts negados:", sorted(rules.denied_hosts))
print("wildcards:", rules.allowed_wildcards)
print()
for url in [
    "https://exemplo.com/robots.txt",
    "https://exemplo.com/community",
    "https://support.exemplo.com/",
    "https://qualquer.exemplo.com/",
    "https://host-de-exemplo.e.exemplo.com/",
    "https://exemplo.com:8443/ping?x=1",
]:
    ok, reason = rules.is_allowed(url)
    print(f"{url:85s} {ok!s:5s} {reason}")

print()
plan = [
    {"id": "a1", "method": "GET", "url": "https://exemplo.com/robots.txt", "reason": "mapear caminhos"},
    {"id": "a2", "method": "GET", "url": "https://console.exemplo.com/", "reason": "fingerprint do console"},
    {"id": "a3", "method": "POST", "url": "https://console.exemplo.com/login",
     "headers": {"content-type": "application/json"}, "body": "{\"email\":\"x\"}",
     "reason": "teste de login"},
    {"id": "a4", "method": "GET",
     "url": "https://host-de-exemplo.e.exemplo.com/", "reason": "sandbox"},
]
actions = validate_actions(plan, rules)
print("plano validado:", len(actions), "ações")
for action in actions:
    print(" ", action["id"], action["method"], action["url"], action["body_len"])

try:
    validate_actions([{"id": "a9", "method": "GET", "url": "https://support.exemplo.com/"}], rules)
except ValueError as exc:
    print("rejeitado corretamente:", exc)
