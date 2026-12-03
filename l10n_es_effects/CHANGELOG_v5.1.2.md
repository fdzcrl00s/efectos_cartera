# Cambios — 18.0.5.1.2

## Saldado de remesas y agrupaciones
- Los selectores y las acciones de saldado filtran por saldo pendiente real. Un efecto con apunte de origen totalmente conciliado ya no se recupera como pendiente por el mero hecho de conservar un estado antiguo.
- Se excluyen los efectos archivados y los efectos que ya están saldados o devueltos.
- El selector de saldado parcial incorpora acciones para seleccionar y deseleccionar todos los efectos visibles.
- El diario elegido en el asistente se mantiene como diario efectivo de la operación; la remesa o agrupación solo proporciona el valor inicial del diario.

## Circular y referencia documental
- El circular inicial del asistente de saldado procede del circular asignado a los efectos seleccionados cuando todos comparten el mismo valor.
- Si el usuario modifica el circular en el asistente de saldado, el valor se guarda en los efectos incluidos en la operación.
- El asistente de devolución comienza con el circular vacío. Si se introduce uno, se guarda en los efectos devueltos y se utiliza para los efectos de sustitución que se creen.
- Al crear un efecto desde un documento, se propone primero el número del documento contable.
- La referencia documental visible solo se muestra en efectos vinculados a un documento/apunte; no se muestra en efectos manuales, agrupaciones ni remesas.

## Trazabilidad de anulaciones
- La anulación de un saldado de agrupación guarda el enlace al asiento de reversión en el histórico (`reversal_move_id`), conservando el asiento original publicado.
- Se mantiene la reversión contable como asiento separado para conservar la trazabilidad.

## Validación
- Validación estática de sintaxis Python y estructura XML incluida en el paquete.
- No se ha ejecutado una instalación ni pruebas funcionales contra una base de datos Odoo 18 en esta entrega.
