# Cartera de Efectos - España (Odoo 18)

Módulo para gestionar efectos de clientes y proveedores, agrupaciones, remesas, cobros/pagos, devoluciones y su trazabilidad contable en Odoo 18.

## Funcionalidades

- Creación y seguimiento de efectos vinculados a vencimientos contables.
- Agrupación de efectos y generación de sus asientos de reclasificación.
- Gestión de remesas con asiento inicial, saldados completos/parciales y devoluciones.
- Integración con el flujo nativo de pagos de Odoo cuando corresponde.
- Histórico de operaciones, distribuciones por efecto y relaciones con asientos.
- Gastos y comisiones separados del principal.
- Reversión contable de operaciones de cartera, conservando el asiento original y su trazabilidad.

## Requisitos

- Odoo 18.0.
- Módulos: `account`, `l10n_es`, `account_journal_general_sequence`, `account_move_name_sequence` y `web`.

## Instalación y actualización

1. Realizar una copia de seguridad de la base de datos y del filestore.
2. Copiar `l10n_es_effects` en una ruta de addons incluida en `addons_path`.
3. Reiniciar el servicio Odoo.
4. Actualizar la lista de aplicaciones.
5. Instalar el módulo o, si ya está instalado, ejecutar **Actualizar**. No reinstalar sobre una base de datos en producción.

Para actualizar desde una versión anterior, revisar primero el changelog y probar la actualización en una copia de la base de datos.

## Criterios de cartera

### Remesas y agrupaciones

- El total se calcula a partir de los efectos reales, activos y actualmente vinculados al contenedor.
- El pendiente se calcula como total menos el neto saldado; las devoluciones registradas reabren el principal correspondiente.
- Los efectos archivados, los registros contenedores y los efectos sintéticos de cartera no se suman como efectos individuales.
- Los saldos se distribuyen mediante líneas de asignación por efecto.

### Asientos de saldado

- Se conserva una línea de contrapartida por efecto, aunque coincidan la cuenta y el tercero.
- La etiqueta identifica el efecto y mantiene, cuando existe, la comunicación introducida por el usuario.
- La línea de liquidez y los gastos/comisiones siguen las opciones del asistente. El diario escogido en el asistente es el que gobierna el asiento.

### Circular y referencias

- El circular se conserva en los efectos y se puede actualizar desde el asistente de saldado.
- El asistente de devolución comienza sin circular; si se introduce uno, se aplica a los efectos de la operación.
- La referencia documental se muestra únicamente cuando existe un documento/apunte relacionado. Los efectos manuales y los contenedores (agrupaciones/remesas) no muestran referencia documental.

### Devoluciones

- La fecha indicada en el asistente gobierna el asiento y el histórico de devolución.
- La fecha técnica de creación del registro sigue siendo la fecha real del sistema.
- Si se crea un nuevo efecto pendiente, su vencimiento inicial utiliza la fecha real de creación, no la fecha contable retroactiva de la devolución.
- Para recibos ordinarios de clientes, el principal se reabre en la cuenta de clientes (430); para proveedores, en la cuenta de proveedores correspondiente. Las cuentas del grupo 431 solo deben utilizarse cuando la naturaleza del instrumento lo requiera.
- Los gastos y comisiones se contabilizan separadamente del principal.

### Anulación

- Las operaciones publicadas se revierten contablemente; no se elimina el asiento original.
- La anulación debe realizarse en orden inverso, empezando por la última operación.
- Si el movimiento está conciliado con extractos bancarios, primero debe deshacerse esa conciliación.
- No se permite deshacer una operación anterior si existen operaciones posteriores dependientes.

### Efectos manuales (tributos, nóminas y otros pagos)

Los efectos manuales sirven para controlar vencimientos que no proceden de una factura comercial gestionada por el módulo. Para tributos, nóminas u obligaciones similares, el módulo no crea automáticamente el asiento que reconoce el gasto o la deuda: ese registro contable debe existir previamente en Odoo.

Hay dos formas de vincular el efecto:

- **Vincular un apunte contable existente (recomendado):** seleccionar una línea publicada, abierta y conciliable. El importe del efecto debe coincidir con el saldo pendiente completo de esa línea. El módulo utiliza ese apunte como origen y los cobros/pagos posteriores pueden conciliarse contra él. No genera un segundo asiento de origen.
- **Crear el efecto sin apunte de origen:** indicar la cuenta destino conciliable y los datos del tercero/beneficiario, importe y vencimiento. Esto crea el registro de cartera, pero no contabiliza por sí solo el gasto ni la deuda original. Debe comprobarse que el asiento que reconoce la obligación existe y que la cuenta elegida es la adecuada para el proceso de pago.

Por tanto, para una nómina o un tributo, el flujo recomendado es contabilizar primero la obligación en su cuenta de balance conciliable y después crear el efecto manual vinculado a ese apunte. Así se controla el vencimiento y el pago sin duplicar el reconocimiento contable.

## Versión

**18.0.5.1.4** — Optimización de listados y operaciones de cartera, navegación de remesas/agrupaciones sin redirecciones encadenadas, filtros por tipo de registro, orden por número de efecto y numeración visible de cinco dígitos. Consultar `CHANGELOG_v5.1.4.md`.

**18.0.5.1.3** — Creación automática e idempotente de efectos tras contabilización/importación, protección frente a restablecimiento a borrador con operaciones de cartera y optimización de consultas de históricos en remesas/agrupaciones. Consultar `CHANGELOG_v5.1.3.md`.

**18.0.5.1.2** — Ajustes de saldo pendiente real en selectores, persistencia del circular en efectos, circular vacío inicial en devoluciones, diario efectivo seleccionado en el asistente y trazabilidad del asiento de reversión de agrupaciones. Consultar `CHANGELOG_v5.1.2.md`.

**18.0.5.1.1** — Ajustes en los totales de remesas/agrupaciones, separación de líneas contables por efecto y separación de la fecha contable de devolución respecto a la fecha inicial del nuevo efecto. Consultar `CHANGELOG_v5.1.1.md`.

## Pruebas

La validación estática del paquete no sustituye las pruebas funcionales en una base Odoo 18 con la misma configuración contable, diarios, métodos de pago y módulos OCA que producción. Antes de desplegar, probar en una copia: saldado completo y parcial, devolución con/sin nuevo efecto, gastos/comisiones, anulación del último saldado y devolución, conciliación bancaria y eliminación de efectos de una remesa.

## Licencia

LGPL-3.


### Corrección de mantenimiento 5.1.2

Esta revisión mantiene la versión `18.0.5.1.2`. Corrige la detección del saldo pendiente en efectos remesados: después del asiento inicial de traspaso, el apunte original está conciliado y el saldo real se consulta en el apunte de destino del asiento inicial de la remesa. También añade selección mediante casillas y acciones de selección/deselección masiva en el asistente de devolución.


### Selección para saldado parcial (5.1.2)
El saldado parcial desde una remesa abre el listado principal de efectos de Odoo del propio módulo. Se utiliza el checkbox nativo de selección de cabecera y el buscador estándar, sin botones auxiliares de selección. El dominio se limita a los efectos pendientes con saldo real de la remesa abierta y el servidor vuelve a validar la pertenencia antes de generar el asistente de pago.
