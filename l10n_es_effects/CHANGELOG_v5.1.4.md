# Cambios — 18.0.5.1.4

## Interfaz y navegación
- El listado principal y el listado de selección de saldado se ordenan por número de efecto descendente.
- Se añaden filtros directos por Efectos, Agrupaciones y Remesas al buscador principal.
- Los listados principales y la lista de efectos de una remesa utilizan paginación con 80 registros por página.
- Las acciones de añadir y retirar efectos vuelven a la ficha de la remesa propietaria en lugar de dejar al usuario en el selector/modal.
- La apertura de remesas y agrupaciones desde efectos utiliza la ficha del modelo contenedor real, evitando encadenar redirecciones a través de `account.effect`.

## Rendimiento
- El total seleccionado y las líneas del asistente de saldado parcial reutilizan el saldo pendiente almacenado y calculado por el modelo de efecto, evitando repetir el cálculo contable individual al abrir el asistente o cambiar la selección.
- Al abrir un pago desde una remesa o agrupación, se comprueba primero si el asiento inicial publicado sigue siendo válido. Si ya lo es, no se reconstruye ni se vuelve a publicar innecesariamente.
- La comprobación de efectos disponibles para devolución en remesas obtiene las asignaciones de pago en bloque, evitando una consulta SQL por cada efecto.
- Se limita la cantidad de filas que se renderizan inicialmente en listados extensos.

## Numeración
- El número de efecto pasa a tener un relleno de cinco dígitos.
- La migración elimina únicamente el cero inicial de los números existentes de seis dígitos; no reasigna números ni modifica identificadores de registros.
- Si detecta una colisión potencial, la migración se detiene antes de modificar los registros.

## Validación
- Validación estática de sintaxis Python, estructura XML, CSV y referencias a archivos del manifest.
- No sustituye las pruebas funcionales en una base Odoo 18 con la configuración contable y los módulos adicionales de producción.

### Fix1 — Normalización de numeración
- La migración normaliza los números de efectos y carteras de seis a cinco cifras eliminando exactamente un cero inicial.
- Se actualizan las copias del número de cartera en efectos, agrupaciones y remesas, así como las etiquetas almacenadas y el orden numérico.
- Las secuencias de efectos y carteras quedan configuradas con relleno de cinco cifras, sin reiniciar sus contadores.
- Se conservan los identificadores internos y los valores numéricos.

### Fix5 — Migración determinista de numeración
- La reparación de Nº Efecto deja de depender de `next_by_id()` durante la migración: reserva números libres a partir del máximo existente y sincroniza el contador global.
- Resuelve duplicados históricos tanto entre números de seis cifras como entre números de cinco y seis cifras, y también duplicados numéricos ya existentes.
- En Nº Cartera elimina únicamente el cero inicial de los valores de seis cifras en agrupaciones, remesas y efectos; las repeticiones en los efectos asociados no se consideran colisiones.
- Recalcula las etiquetas almacenadas para mantenerlas coherentes con la numeración corregida.
- Conserva IDs, relaciones y asientos contables.
