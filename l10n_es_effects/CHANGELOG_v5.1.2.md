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


### Corrección de mantenimiento 5.1.2 (sin cambio de versión)

- Corregido el cálculo del pendiente de efectos ya incorporados a una remesa: tras el asiento inicial, el apunte original queda conciliado y el saldo abierto debe obtenerse del apunte de destino del asiento inicial de remesa.
- El asistente de saldado parcial vuelve a detectar los efectos remesados con saldo real pendiente, incluidos los que ya han tenido saldados parciales.
- En la selección de devoluciones se incorporan casillas de selección y acciones para seleccionar o deseleccionar todos los efectos.
- Se mantiene la versión del módulo en `18.0.5.1.2`, tal como se solicita para esta corrección.


### Ajuste de interfaz de selección para saldado parcial
- El saldado parcial de una remesa abre ahora el listado principal de efectos, reutilizando su selección nativa mediante checkbox de cabecera y el buscador estándar.
- El dominio del listado se restringe a los efectos elegibles asociados a la remesa desde la que se inició la operación.
- La acción de saldar vuelve a validar en servidor que todos los registros seleccionados pertenecen a esa remesa y conservan saldo pendiente.
- Se eliminan los botones auxiliares de seleccionar/deseleccionar todos de este flujo; la selección se realiza con el comportamiento estándar del listado.


### Ajuste de selección en asistentes (sin cambio de versión)
- La selección de saldados parciales y devoluciones permanece dentro del asistente; no abre el listado principal.
- Las líneas usan el campo booleano nativo de Odoo en modo editable, mostrando casillas en lugar de interruptores.
- Eliminados los botones auxiliares de seleccionar/deseleccionar todos: la selección se hace directamente en cada fila.
- Añadido buscador en la selección de devoluciones, manteniendo el buscador del saldado parcial.
- Los registros de ambos asistentes se generan exclusivamente desde los efectos elegibles de la remesa/agrupación de origen.
