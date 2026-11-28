---
type: regex
pattern: '(class\s+\w*(Factory|Strategy|Registry|Dispatcher)\b|class\s+\w*Notif\w*\s*\((ABC|Protocol)\)|NotificationChannel|class\s+\w*(Sms|SMS|Slack|Push)\w*)'
match: not_contains
target: files
---
