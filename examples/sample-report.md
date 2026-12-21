---
tipo: reporte
fecha: 2026-12-21
---

# Reporte matutino - 2026-12-21 16:26 UTC

Estado general: 🔴 · solo lectura · 3 entorno(s)

## Resumen

| Entorno | Estado | ASG / Target groups | Alarmas CloudWatch | AWS Backup | Prox. vencimiento |
|---|---|---|---|---|---|
| prod-east | 🔴 | 🟢 | 🔴 | 🔴 | - |
| prod-west | 🟢 | 🟢 | - | 🟢 | - |
| staging | ⚪ | ⚪ | ⚪ | ⚪ | - |

## 🔴 prod-east

cuenta 123456789012 · region us-east-1 · 0.4 s

- 🟢 **ASG / Target groups** - 2 ASG revisados, 0 con problemas
- 🔴 **Alarmas CloudWatch** - 2 en ALARM (ignoradas: 0)
    - 🔴 orders-queue-depth en ALARM desde 2026-12-21 16:26 UTC (hace 0 min)
    - 🟡 web-cpu-high en ALARM desde 2026-12-21 16:26 UTC (hace 0 min)
- 🔴 **AWS Backup** - 1 recursos revisados, 1 con problemas
    - 🔴 RDS orders-db: ultimo respaldo hace 80 h (2026-12-18 08:26 UTC)

## 🟢 prod-west

cuenta 123456789012 · region us-east-1 · 0.3 s

- 🟢 **ASG / Target groups** - 2 ASG revisados, 0 con problemas
- 🟢 **AWS Backup** - 1 recursos revisados, 0 con problemas

## ⚪ staging

**Sin sesion:** sin credenciales (inicia sesion: aws sso login --profile example-staging)

Se omite este entorno; el resto del reporte no se ve afectado.

## Leyenda

🟢 todo en orden · 🟡 revisar hoy · 🔴 actuar ya · ⚪ sin datos (sin sesion o credenciales vencidas)
