# Cambios — 18.0.5.1.3

## Creación automática de efectos desde facturas
- La generación de efectos se ejecuta al contabilizar facturas y también cuando una importación o integración crea/escribe directamente una factura ya contabilizada.
- La generación es idempotente: utiliza el apunte de vencimiento como clave única y no duplica efectos al repetir la operación.
- Se respetan los vencimientos múltiples, la dirección real del saldo y la moneda del apunte.

## Protección de facturas
- No se permite restablecer a borrador una factura con efectos de cartera que tengan operaciones activas: cobros/pagos, devoluciones, agrupaciones o remesas.
- El mensaje indica que primero deben anularse las operaciones desde Cartera.

## Rendimiento de remesas y agrupaciones
- Se sustituye la carga y ordenación en Python de todo el histórico de una remesa por una consulta ordenada y limitada a la última operación publicada.
- La recuperación de operaciones conjuntas en borrador consulta directamente el histórico relacionado con la remesa.
- Se agrupa la obtención del histórico de agrupaciones para evitar consultas individuales por cada agrupación al abrir contenedores grandes.
- Se añaden índices a las relaciones de remesa, agrupación y asiento del histórico para acelerar filtros habituales.

## Criterio de anulación
- Las operaciones conjuntas se anulan desde su remesa/agrupación; los pagos nativos individuales no se cancelan aisladamente si forman parte de un asiento conjunto.
- Se conserva el asiento original y se registra su reversión. Si hay conciliación bancaria, primero debe deshacerse desde conciliación bancaria.

## Validación
- Compilación de Python, análisis sintáctico XML e integridad del ZIP.
- No se ha ejecutado una instalación ni pruebas funcionales en una base de datos Odoo 18. Es necesaria una validación con facturas importadas, vencimientos múltiples y remesas de gran volumen.
