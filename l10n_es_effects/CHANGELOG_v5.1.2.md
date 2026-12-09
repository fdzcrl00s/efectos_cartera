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


### Correcciones adicionales sobre 18.0.5.1.2

- En el selector de saldado parcial de remesa se oculta la acción «Añadir seleccionados» para evitar ejecutar por error la acción de incorporar efectos ya remesados. La acción de añadir también queda protegida frente a ese contexto.
- Se almacena el campo de empresa mostrado en el listado para permitir su ordenación alfabética.
- En los saldados de agrupaciones y remesas, así como en las devoluciones, los gastos y comisiones generan apuntes de liquidez 572 separados del principal cuando «Agrupar apuntes en banco» está desmarcado; al marcarlo se mantiene un único apunte neto de banco.

### Corrección adicional — selector de saldado parcial
- El saldado parcial abre ahora una vista de lista exclusiva, con la acción «Saldar seleccionados» siempre visible.
- Esta vista no incluye las acciones «Añadir seleccionados» de remesas o agrupaciones, evitando que el listado de saldado parcial ejecute el flujo de incorporación de efectos.
- Se mantiene la validación del servidor para comprobar que los efectos seleccionados siguen perteneciendo a la remesa y tienen saldo pendiente.


## Fix 3 — cierre de 18.0.5.1.2

- En devoluciones parciales de remesa, crear automáticamente un nuevo efecto pendiente por el importe devuelto, aunque no se marque la opción opcional de creación para devoluciones completas.
- Permitir la reasignación interna controlada del apunte de origen al devolver un efecto individual, evitando el bloqueo de sustitución del apunte.
- Incluir los asientos de reversión en los accesos de asientos contables del efecto y de la remesa, y mostrar la referencia de anulación en el histórico de pagos del efecto.
- Mostrar la acción «Saldar seleccionados» en el listado parcial solo cuando haya registros seleccionados (acción de cabecera estándar, sin `display=always`).
