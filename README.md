<div align="center">

# 🚦 aws-morning-report

**Tu revisión matutina de AWS en un solo comando: un semáforo por cuenta, en segundos.**

Revisa tus cuentas de AWS (servidores, alarmas, respaldos y certificados) y te dice en una tabla qué está 🟢 bien, qué hay que mirar hoy 🟡, qué requiere acción ya 🔴 y de qué no hay datos ⚪. **Solo lectura**: nunca crea, cambia ni borra nada.

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![boto3](https://img.shields.io/badge/boto3-AWS%20SDK-FF9900?logo=amazonaws&logoColor=white)
[![tests](https://github.com/AndreLau11/aws-morning-report/actions/workflows/tests.yml/badge.svg)](https://github.com/AndreLau11/aws-morning-report/actions/workflows/tests.yml)
![Solo lectura](https://img.shields.io/badge/AWS-solo%20lectura-2ea44f)
![Tests](https://img.shields.io/badge/tests-105%20offline-success)

[Qué hace](#-qué-hace-en-30-segundos) · [Qué revisa](#-qué-revisa-y-cuándo-avisa) · [Inicio rápido](#-inicio-rápido) · [Configuración](#%EF%B8%8F-configuración) · [Cómo funciona](#-cómo-funciona) · [Permisos](#-permisos-iam-mínimos) · [FAQ](#-faq)

</div>

---

> 🇬🇧 **TL;DR (English):** A read-only, multi-account AWS health "traffic light" for your morning routine. For each environment (profile + region) it checks Auto Scaling groups and target groups, CloudWatch alarms in ALARM, AWS Backup freshness and failed jobs, and certificate expiry (ACM, IAM, load-balancer listeners, optional TLS handshake). The output is Obsidian-friendly Markdown or JSON; expired SSO sessions show up grey and never break the rest of the run. Python 3.10+, boto3, 105 tests running offline with `moto`.

## 🧭 Qué hace, en 30 segundos

Imagina que cada mañana tienes que confirmar que tus sistemas en AWS están sanos. Este programa hace esa ronda por ti:

1. **Entra a cada cuenta o entorno** que configuraste (por ejemplo `prod-east`, `prod-west`, `staging`) con tus perfiles de AWS.
2. **Revisa cuatro cosas en cada uno**:
   - 🖥️ **Servidores**: ¿están corriendo todas las instancias que deberían, y el balanceador las ve sanas?
   - 🚨 **Alarmas**: ¿hay alarmas de CloudWatch encendidas ahora mismo? ¿desde cuándo?
   - 💾 **Respaldos**: ¿se hizo el respaldo de anoche? ¿falló algún trabajo de respaldo?
   - 🔐 **Certificados**: ¿vence pronto algún certificado SSL? ¿lo está usando un sitio en producción?
3. **Le pone un color a cada cosa** según reglas que tú ajustas.
4. **Te entrega un reporte**: arriba una tabla de semáforos para ver todo de un vistazo y abajo **solo el detalle de lo que no está verde**, para que vayas directo a lo importante.

Si en una cuenta tu sesión de AWS venció, **no se cae ni se pone en rojo**: esa cuenta sale en ⚪ gris con el motivo y el comando para volver a entrar, y el resto del reporte sigue normal.

## 😩 → 😌 Antes y después

| Sin esta herramienta | Con `aws-morning-report` |
|---|---|
| Diez pestañas de la consola y varios inicios de sesión. | Un solo comando. |
| Cada día se revisa distinto, según la prisa. | Siempre los mismos criterios: resultados comparables día a día. |
| Los certificados se olvidan hasta que vencen y un sitio se cae. | Avisa con 30 días de anticipación y sube a 🔴 si el que vence está en uso. |
| Una sesión vencida hace que "no se pueda revisar nada". | Esa cuenta queda en ⚪ y las demás se revisan igual. |
| Miedo a tocar producción por accidente. | Imposible: solo usa operaciones de lectura, y un candado en el código rechaza cualquier otra. |

## 🚦 Qué revisa y cuándo avisa

| Chequeo | Qué mira | 🟡 Revisar hoy | 🔴 Actuar ya |
|---|---|---|---|
| 🖥️ **`asg`** | Grupos de autoescalado (ASG) y la salud de sus *target groups* en el balanceador. | Menos instancias en servicio que las deseadas, o algún target *unhealthy*. | Ninguna instancia en servicio, o ningún target sano. |
| 🚨 **`alarms`** | Alarmas de CloudWatch en estado `ALARM` (simples y compuestas), en todas las regiones configuradas. | Cualquier alarma encendida. | Una alarma que marcaste como crítica (por patrón de nombre). |
| 💾 **`backup`** | AWS Backup: antigüedad del último respaldo de cada recurso y trabajos recientes fallidos. | Último respaldo de hace más de 26 h, recurso sin respaldos o trabajo fallido. | Último respaldo de hace más de 72 h, o trabajo fallido con el respaldo ya atrasado. |
| 🔐 **`certs`** | Certificados de ACM, certificados de servidor de IAM, los que usan los balanceadores y, opcional, una conexión TLS real a tus dominios. | Vence en menos de 30 días, validación pendiente, o vence pronto pero nadie lo usa. | Vencido, o vence en 7 días o menos **y está en uso**. |
| 🔑 **sesión** | Que el perfil exista y las credenciales funcionen. | — | — → **⚪ gris**: sin sesión; la cuenta se omite y se explica por qué. |

Todos los límites (horas, días, nombres a incluir, ignorar o marcar como críticos) se cambian en `config.yaml`.

## 📸 Así se ve el reporte

<details open>
<summary><b>Reporte de ejemplo</b> (datos inventados, ilustrativo)</summary>

```markdown
# Reporte matutino - 2026-12-21 08:30 UTC

Estado general: 🔴 · solo lectura · 3 entorno(s)

## Resumen

| Entorno   | Estado | ASG / Target groups | Alarmas CloudWatch | AWS Backup | Certificados | Prox. vencimiento |
|-----------|--------|---------------------|--------------------|------------|--------------|-------------------|
| prod-east | 🔴     | 🟡                  | 🔴                 | 🟢         | 🟡           | 2027-01-09 (19 d) |
| prod-west | 🟢     | 🟢                  | 🟢                 | 🟢         | 🟢           | 2027-03-02 (70 d) |
| staging   | ⚪     | ⚪                  | ⚪                 | ⚪         | ⚪           | -                 |

## 🔴 prod-east

cuenta 123456789012 · region us-east-1 · 4.1 s

- 🟡 **ASG / Target groups** - 3 ASG revisados, 1 con problemas
    - 🟡 web-asg 2/3 InService, TG 2 healthy, 1 unhealthy (i-0abc Target.Timeout)
- 🔴 **Alarmas CloudWatch** - 2 en ALARM (ignoradas: 3)
    - 🔴 orders-queue-depth en ALARM desde 2026-12-21 05:12 UTC (hace 3 h 18 min)
    - 🟡 web-cpu-high en ALARM desde 2026-12-21 07:40 UTC (hace 50 min)
- 🟢 **AWS Backup** - 14 recursos revisados, 0 con problemas
- 🟡 **Certificados** - proximo vence 2027-01-09 (19 d) ACM shop.example.com
    - 🟡 ACM shop.example.com [ISSUED] vence 2027-01-09 (en 19 d) - uso: web-alb:443

## ⚪ staging

**Sin sesion:** sin credenciales (inicia sesion: aws sso login --profile example-staging)
Se omite este entorno; el resto del reporte no se ve afectado.
```

</details>

**Cómo leerlo:** la tabla responde "¿está todo bien?" en un segundo. Debajo, cada entorno con problemas dice **qué** pasa, **dónde** y **desde cuándo**. En el ejemplo: hay una alarma crítica de la cola de pedidos desde hace 3 horas (🔴), un servidor que el balanceador no ve sano (🟡) y un certificado en uso que vence en 19 días (🟡).

La salida real de la demo, generada sin ninguna cuenta de AWS, está en [`examples/sample-report.md`](examples/sample-report.md). El formato JSON (`--format json`) trae lo mismo más **todos** los hallazgos, incluidos los verdes, para integrarlo con otras herramientas.

## 🚀 Inicio rápido

```bash
git clone https://github.com/AndreLau11/aws-morning-report.git
cd aws-morning-report
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# ¿Quieres verlo funcionar sin cuenta de AWS? Demo con datos simulados:
python examples/demo_moto.py

# Con tus cuentas:
cp config.example.yaml config.yaml   # ajusta perfiles, regiones y umbrales
aws sso login --profile example-prod

python -m aws_morning_report --config config.yaml                        # reporte en la consola
python -m aws_morning_report --config config.yaml --env prod-east        # un solo entorno
python -m aws_morning_report --config config.yaml --format json --out report.json
python -m aws_morning_report --config config.yaml --out "Reporte 2026-12-21.md"   # directo a tu vault de Obsidian
```

**Código de salida**, para automatizarlo con cron, el Programador de tareas o un pipeline:

| Código | Significado |
|:---:|---|
| `0` | Todo bien (los amarillos no cuentan como falla). |
| `1` | Hay al menos un 🔴. |
| `2` | Sin rojos, pero algún entorno quedó ⚪ sin datos. |
| `3` | Error en la configuración. |

## ⚙️ Configuración

`config.example.yaml` viene comentado línea por línea. Lo esencial:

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

Las opciones se resuelven en capas: los valores de fábrica de cada chequeo, luego `defaults:` y por último lo que pongas en cada entorno.

## 🔍 Cómo funciona

```mermaid
flowchart LR
    CFG[config.yaml] --> RUN[runner<br/>un hilo por entorno]
    RUN --> S{¿sesión válida?<br/>perfil + STS}
    S -- no --> G[⚪ gris<br/>entorno omitido<br/>con el motivo]
    S -- sí --> C1[🖥️ asg]
    S -- sí --> C2[🚨 alarms]
    S -- sí --> C3[💾 backup]
    S -- sí --> C4[🔐 certs]
    C1 & C2 & C3 & C4 --> R[resultado por chequeo<br/>🟢 🟡 🔴 + hallazgos]
    G --> OUT
    R --> OUT[reporte<br/>Markdown / JSON]
    OUT --> EXIT[código de salida 0 / 1 / 2]
```

1. Lee `config.yaml` y arma la lista de entornos.
2. Revisa todos los entornos **en paralelo**, uno por hilo.
3. En cada entorno primero valida la sesión. Si no sirve, lo marca ⚪ y sigue con los demás.
4. Corre cada chequeo de forma aislada: si a uno le falta un permiso, ese chequeo queda 🟡 *no verificable* y los demás siguen.
5. Junta los resultados, el peor color manda, y genera el reporte y el código de salida.

<details>
<summary><b>Estructura del código</b></summary>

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

Agregar un chequeo nuevo es crear un módulo con `NAME`, `TITLE`, `DEFAULTS` y `run(ctx, opts, now)` que devuelva un `CheckResult`, más una línea en el registro.
</details>

## 🔒 Permisos IAM mínimos

El rol o *permission set* con el que lo corras necesita **solo acciones de lectura**:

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

## 🧩 Decisiones de diseño

| Decisión | Por qué |
|---|---|
| **Solo lectura, con doble candado** | Los chequeos solo llaman `describe_*`, `list_*` y `get_*`, y además cada cliente va envuelto en un `ReadOnlyClient` que rechaza cualquier otra operación. Un test escanea el código buscando verbos de escritura. |
| **Gris no es rojo** | Una sesión de SSO vencida no es un incidente, es falta de datos: se muestra aparte, con el motivo y el comando para volver a entrar. |
| **Un fallo no tumba al resto** | Cada consulta está aislada: si falta un permiso o una región no responde, ese hallazgo es 🟡 *no verificable* y el reporte continúa. |
| **"En uso" define la gravedad de un certificado** | Un certificado vencido que nadie usa es ruido; uno que vence en tres días detrás de un balanceador es una urgencia. Por eso se cruza ACM con los listeners. |
| **Alarmas de *scale-in* ignoradas por defecto** | Las alarmas `AlarmLow` de Target Tracking saltan en operación normal; se cuentan aparte para no ensuciar el semáforo. |
| **Un respaldo fallido ya "curado" no alarma** | Si el último trabajo de un recurso terminó bien, un fallo anterior dentro de la ventana no se reporta. |
| **Salida pensada para Obsidian** | Frontmatter, tablas y listas planas: se guarda directo en un vault y se compara un día contra otro. |
| **Pruebas 100 % offline** | `moto` simula ASG, CloudWatch, ACM y balanceadores; AWS Backup se prueba con `botocore.stub`. Los tests corren con `--disable-socket`: nada sale a la red. |

## ❓ FAQ

<details>
<summary><b>¿Puede modificar algo en mi cuenta?</b></summary>

No. Solo usa operaciones de lectura y además un cliente que rechaza todas las demás (ver *Decisiones de diseño*).
</details>

<details>
<summary><b>¿Funciona con AWS SSO?</b></summary>

Sí: usa cualquier perfil de `~/.aws/config`. Si el token venció, ese entorno sale en gris con la instrucción `aws sso login --profile …`.
</details>

<details>
<summary><b>¿Y si tengo una sola cuenta, sin perfiles con nombre?</b></summary>

Omite `profile` y se usa la cadena de credenciales por defecto de boto3 (variables de entorno, rol de instancia, etc.).
</details>

<details>
<summary><b>¿Revisa los certificados de CloudFront?</b></summary>

Los certificados de ACM que usa CloudFront viven en `us-east-1`: agrégala a `extra_regions` y aparecerán marcados como en uso.
</details>

<details>
<summary><b>¿Por qué no aparece mi alarma de DynamoDB o Target Tracking?</b></summary>

Probablemente coincide con un patrón de `alarms.ignore`. Si redefines esa lista, **reemplaza** la de fábrica.
</details>

<details>
<summary><b>¿Cómo lo programo para que corra solo cada mañana?</b></summary>

Con cron, el Programador de tareas de Windows o EventBridge + CodeBuild: `python -m aws_morning_report --config config.yaml --out reporte.md`. El código de salida distingue rojo (1) de sin datos (2).
</details>

<details>
<summary><b>¿Cómo corro los tests?</b></summary>

`pip install -e ".[dev]"` y luego `pytest`. No hace falta ninguna credencial real: son 105 tests que corren sin conexión.
</details>

## 📈 En uso real

Nació para revisar cada mañana varias cuentas AWS de producción, una ronda que antes se hacía a mano en la consola. Esta versión es una reescritura genérica y abierta de ese flujo: los mismos criterios de semáforo, sin nada específico de ninguna organización.

---

<div align="center">

Hecho por **Hector Lau** · automatización de infraestructura en la nube con Python

</div>
