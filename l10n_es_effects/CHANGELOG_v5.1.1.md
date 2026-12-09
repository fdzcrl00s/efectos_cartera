# Changelog 5.1.1

## 18.0.5.1.1

- Remesas: el total considera únicamente efectos individuales activos actualmente vinculados. El pendiente se deriva del total menos saldados netos, incorporando las devoluciones como reapertura del principal y excluyendo operaciones anuladas.
- Agrupaciones: se aplica el mismo criterio de total y pendiente basado en asignaciones de saldos.
- Saldados: se evita agrupar líneas de contrapartida de efectos distintos aunque compartan cuenta, tercero y moneda.
- Etiquetas: cada línea de contrapartida identifica el efecto incluso cuando se informa una comunicación común.
- Devoluciones: se utiliza la cuenta de clientes/proveedores del tercero para reabrir el principal, evitando utilizar automáticamente una cuenta de agrupación/efectos como 4315 para recibos ordinarios.
- Fechas: el asiento y el histórico mantienen la fecha indicada para la devolución; el nuevo efecto pendiente recibe como vencimiento inicial la fecha real del sistema.
- README: se documentan instalación, criterios contables, funcionamiento y pruebas recomendadas.

## Validación pendiente

Esta entrega requiere pruebas funcionales en una base Odoo 18 de pruebas. En particular, deben validarse conciliaciones y anulaciones con pagos nativos, agrupaciones y extractos bancarios antes de desplegar en producción.
