# aws-morning-report

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![boto3](https://img.shields.io/badge/boto3-AWS%20SDK-FF9900?logo=amazonaws&logoColor=white)
[![tests](https://github.com/AndreLau11/aws-morning-report/actions/workflows/tests.yml/badge.svg)](https://github.com/AndreLau11/aws-morning-report/actions/workflows/tests.yml)

Un **semáforo matutino** de salud para varias cuentas AWS: en un minuto, antes del café, sabes qué entornos están 🟢, cuáles hay que mirar hoy 🟡, cuáles requieren acción 🔴 y de cuáles no hay datos ⚪. **Solo lectura**: nunca crea, cambia ni borra nada en AWS.

> *TL;DR (English): a read-only, multi-account AWS health "traffic light" for your morning routine. For each environment (profile + region) it checks Auto Scaling groups / target groups, CloudWatch alarms in ALARM, AWS Backup freshness and failed jobs, and certificate expiry (ACM, IAM, listeners, optional TLS handshake). Output is Obsidian-friendly Markdown or JSON; expired SSO sessions are reported as grey and never break the rest of the run. Python 3.10+, boto3, tested offline with `moto`.*

## Problema que resuelve

Cuando operas varias cuentas de producción, la revisión de cada mañana son diez pestañas de consola y cuatro perfiles de SSO: ¿hay algún grupo de autoescalado sin instancias?, ¿qué alarmas siguen en rojo?, ¿corrió el respaldo de anoche?, ¿cuándo vence el próximo certificado? Hacerlo a mano es lento, se hace distinto cada día y los certificados se olvidan hasta que vencen.

`aws-morning-report` convierte esa revisión en un solo comando con un resultado **comparable día a día**: una tabla de semáforos por entorno y, debajo, solo el detalle de lo que no está verde.

## Qué revisa

| Chequeo | Qué mira | 🟡 amarillo | 🔴 rojo |
|---|---|---|---|
| **`asg`** | Auto Scaling groups y salud de sus target groups | menos instancias `InService` que las deseadas; targets `unhealthy` | ninguna instancia `InService`; ningún target `healthy` |
| **`alarms`** | Alarmas de CloudWatch en `ALARM` (métricas y compuestas), en todas las regiones configuradas | cualquier alarma en `ALARM` | alarma que coincide con un patrón `critical` |
| **`backup`** | AWS Backup: antigüedad del último respaldo por recurso y jobs recientes fallidos | último respaldo > 26 h; recurso sin ningún punto; job `FAILED`/`EXPIRED`/`ABORTED`/`PARTIAL` | último respaldo > 72 h; job fallido con respaldo atrasado |
| **`certs`** | Certificados ACM, IAM *server certificates*, certificados de listeners HTTPS/TLS y, opcional, handshake TLS a hosts públicos | vence en < 30 d; ACM `PENDING_VALIDATION`; vence en ≤ 7 d pero sin uso | vencido o ≤ 7 d **en uso**; ACM en uso con estado distinto de `ISSUED` |
| **sesión** | Que el perfil exista y las credenciales sirvan (STS) | n/d | n/d → **⚪ gris**: sin sesión o credenciales vencidas; el entorno se omite y se explica por qué |

Todos los umbrales (horas, días, patrones glob de inclusión/exclusión, alarmas ignoradas o críticas) se cambian en `config.yaml`. Los certificados se consideran **en uso** si ACM los reporta en `InUseBy` o si algún listener de un ALB/NLB los referencia.

## Inicio rápido

```bash
git clone https://github.com/AndreLau11/aws-morning-report.git
cd aws-morning-report
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"            # o: pip install -r requirements.txt

cp config.example.yaml config.yaml   # ajusta perfiles, regiones y umbrales
aws sso login --profile example-prod

python -m aws_morning_report --config config.yaml                       # Markdown a consola
python -m aws_morning_report --config config.yaml --env prod-east       # un solo entorno
python -m aws_morning_report --config config.yaml --format json --out report.json
python -m aws_morning_report --config config.yaml --out "Reporte 2026-12-21.md"   # directo a tu vault
```

**Código de salida:** `0` todo bien (los amarillos no rompen), `1` hay algún 🔴, `2` sin rojos pero algún entorno quedó ⚪ sin datos, `3` error de configuración. Útil para cron o para un banner en tu terminal.

Sin cuenta real, puedes ver el reporte de muestra con datos simulados: `python examples/demo_moto.py`.

## Configuración

`config.example.yaml` está comentado de punta a punta. Lo esencial:

```yaml
defaults:                      # vale para todos los entornos
  backup: { max_age_hours: 26, critical_age_hours: 72 }
  certs:  { warn_days: 30, critical_days: 7 }

environments:
  prod-east:
    profile: example-prod      # perfil de ~/.aws/config
    region: us-east-1
    asg:    { include: ["web-*", "worker-*"] }
    alarms: { critical: ["orders-*-dlq-*"] }
    certs:  { tls_hosts: ["www.example.com"] }
  prod-west:
    profile: example-prod-west
    region: us-west-2
    extra_regions: [us-east-1]  # alarmas, respaldos y certificados también en estas regiones
  staging:
    profile: example-staging
    checks: [asg, alarms]       # solo estos chequeos
```

Las opciones se resuelven en capas: valores del módulo < `defaults:` < el entorno. Cada chequeo documenta sus claves en su `DEFAULTS` (`aws_morning_report/checks/*.py`).

## Cómo funciona

```mermaid
flowchart LR
    CFG[config.yaml] --> RUN[runner<br/>un hilo por entorno]
    RUN --> S{sesión válida?<br/>perfil + STS}
    S -- no --> G[⚪ gris<br/>entorno omitido<br/>con el motivo]
    S -- sí --> C1[asg]
    S -- sí --> C2[alarms]
    S -- sí --> C3[backup]
    S -- sí --> C4[certs]
    C1 & C2 & C3 & C4 --> R[resultado por chequeo<br/>🟢 🟡 🔴 + hallazgos]
    G --> OUT
    R --> OUT[report<br/>Markdown / JSON]
    OUT --> EXIT[código de salida 0 / 1 / 2]
```

```
aws_morning_report/
  cli.py        # argumentos y código de salida
  config.py     # YAML -> entornos y opciones por capas
  session.py    # perfil + STS; cliente envuelto en solo lectura
  runner.py     # paralelismo por entorno y aislamiento de fallos
  models.py     # Level (🟢🟡🔴⚪), Finding, CheckResult, EnvReport
  report.py     # Markdown (Obsidian) y JSON
  checks/       # asg.py, alarms.py, backup.py, certs.py (+ registro en __init__.py)
tests/          # pytest + moto (+ Stubber donde moto no modela la API)
examples/       # demo_moto.py: reporte de muestra sin cuenta real
```

Agregar un chequeo nuevo = un módulo con `NAME`, `TITLE`, `DEFAULTS` y `run(ctx, opts, now)` que devuelve un `CheckResult`, más una línea en el registro.

## Ejemplo de salida (datos inventados)

Ilustrativo. La salida real de la demo offline con `moto` está en [`examples/sample-report.md`](examples/sample-report.md) (`python examples/demo_moto.py`).

```markdown
---
tipo: reporte
fecha: 2026-12-21
---
# Reporte matutino - 2026-12-21 08:30 UTC

Estado general: 🔴 · solo lectura · 3 entorno(s)

## Resumen

| Entorno | Estado | ASG / Target groups | Alarmas CloudWatch | AWS Backup | Certificados | Prox. vencimiento |
|---|---|---|---|---|---|---|
| prod-east | 🔴 | 🟡 | 🔴 | 🟢 | 🟡 | 2027-01-09 (19 d) |
| prod-west | 🟢 | 🟢 | 🟢 | 🟢 | 🟢 | 2027-03-02 (70 d) |
| staging | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | - |

## 🔴 prod-east

cuenta 123456789012 · region us-east-1 · 4.1 s

- 🟡 **ASG / Target groups** - 3 ASG revisados, 1 con problemas
    - 🟡 web-asg 2/3 InService, TG 2 healthy, 1 unhealthy (i-0abc Target.Timeout)
- 🔴 **Alarmas CloudWatch** - 2 en ALARM (ignoradas: 3)
    - 🔴 orders-queue-depth en ALARM desde 2026-12-21 05:12 UTC (hace 3 h 18 min)
    - 🟡 web-cpu-high en ALARM desde 2026-12-21 07:40 UTC (hace 50 min)
- 🟢 **AWS Backup** - 14 recursos revisados, 0 con problemas
- 🟡 **Certificados** - ACM 6, IAM 0, listeners 3, TLS 1/1; proximo vence 2027-01-09 (19 d) ACM shop.example.com
    - 🟡 ACM shop.example.com [ISSUED] vence 2027-01-09 (en 19 d) - uso: web-alb:443

## ⚪ staging

**Sin sesion:** sin credenciales (inicia sesion: aws sso login --profile example-staging)

Se omite este entorno; el resto del reporte no se ve afectado.

## Leyenda

🟢 todo en orden · 🟡 revisar hoy · 🔴 actuar ya · ⚪ sin datos (sin sesion o credenciales vencidas)
```

El JSON (`--format json`) trae lo mismo más **todos** los hallazgos (incluidos los verdes) y metadatos por chequeo.

## Permisos IAM mínimos (solo lectura)

El rol o permission set con el que corras el reporte necesita únicamente acciones de lectura:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "MorningReportReadOnly",
      "Effect": "Allow",
      "Action": [
        "autoscaling:DescribeAutoScalingGroups",
        "elasticloadbalancing:DescribeLoadBalancers",
        "elasticloadbalancing:DescribeListeners",
        "elasticloadbalancing:DescribeListenerCertificates",
        "elasticloadbalancing:DescribeTargetHealth",
        "cloudwatch:DescribeAlarms",
        "backup:ListProtectedResources",
        "backup:ListBackupJobs",
        "acm:ListCertificates",
        "acm:DescribeCertificate",
        "iam:ListServerCertificates"
      ],
      "Resource": "*"
    }
  ]
}
```

`sts:GetCallerIdentity` no requiere permisos. Si recortas la policy, el chequeo afectado aparece como 🟡 *no verificable* con el error de AWS, en vez de fallar en silencio.

## Decisiones de diseño

- **Solo lectura, dos veces.** Los chequeos solo llaman a `describe_*`, `list_*` y `get_*`, y además cada cliente va envuelto en un `ReadOnlyClient` que lanza error ante cualquier otra operación. Un test escanea el código buscando verbos de escritura.
- **Gris no es rojo.** Una sesión de SSO vencida no es un incidente; es falta de datos. Se muestra aparte (⚪), con el motivo y el comando para volver a entrar, y el resto del reporte sigue.
- **Un fallo no tumba al resto.** Cada sub-consulta está aislada: si falta un permiso o una región no responde, el hallazgo es 🟡 *no verificable* (en regiones extra, solo informativo) y el reporte continúa.
- **"En uso" decide la gravedad de un certificado.** Un certificado vencido que nadie usa es ruido; uno que vence en tres días detrás de un listener es una urgencia. Por eso se cruza ACM con los listeners.
- **Alarmas de scale-in ignoradas por defecto.** Las alarmas `AlarmLow` de Target Tracking saltan en operación normal; se cuentan aparte para que no ensucien el semáforo.
- **Un job fallido ya "curado" no alarma.** Si el último job de un recurso terminó bien, un fallo anterior dentro de la ventana no se reporta.
- **Salida pensada para Obsidian.** Frontmatter, tablas y listas planas: se puede guardar directo en un vault y comparar un día contra otro.
- **Pruebas offline.** `moto` simula ASG, CloudWatch, ACM y balanceadores; AWS Backup se prueba con `botocore.stub` porque moto cubre esa API solo en parte. Los tests corren con `--disable-socket` para garantizar que nada sale a la red.

## FAQ

**¿Puede modificar algo en mi cuenta?** No. Ver *Decisiones de diseño*: solo operaciones de lectura y un cliente que rechaza el resto.

**¿Funciona con SSO?** Sí: usa cualquier perfil de `~/.aws/config`. Si el token venció, ese entorno sale en gris con la instrucción `aws sso login --profile …`.

**¿Y con una sola cuenta o sin perfil con nombre?** Omite `profile` y se usa la cadena de credenciales por defecto de boto3 (variables de entorno, rol de instancia, etc.).

**¿Revisa certificados de CloudFront?** Los certificados de ACM que usa CloudFront viven en `us-east-1`: agrégala a `extra_regions` y aparecerán, marcados como en uso por `InUseBy`.

**¿Por qué mi alarma de DynamoDB/Target Tracking no aparece?** Probablemente coincide con un patrón de `alarms.ignore`. Si lo redefines, esa lista **reemplaza** la de fábrica.

**¿Cómo lo programo?** Con cron / Task Scheduler / EventBridge + CodeBuild: `python -m aws_morning_report --config config.yaml --out reporte.md`; el código de salida distingue rojo (1) de sin datos (2).

**¿Cómo corro los tests?** `pip install -e ".[dev]"` y luego `pytest`. No hace falta ninguna credencial real.

## En uso real

Nació para revisar cada mañana varias cuentas AWS de producción. Esta versión es una reescritura genérica y de código abierto de ese flujo: mismos criterios de semáforo, sin nada específico de ninguna organización.

---

Hecho por **Hector Lau**
