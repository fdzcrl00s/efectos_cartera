# Cartera de Efectos — 18.0.5.1.3.1 (Fix 1)

## Corrección de totales y saldos residuales

- La distribución de históricos antiguos ya no se recalcula proporcionalmente sobre la composición actual de la remesa o agrupación. Se respeta la selección de efectos registrada en cada operación.
- Si un histórico tiene asignaciones parciales, el cálculo solo distribuye la parte que todavía no está asignada y únicamente entre los efectos incluidos en esa operación.
- Al añadir/quitar efectos o cambiar importes/actividad, se refrescan tanto la remesa o agrupación anterior como la nueva: total, importe pendiente, importe saldado cuando corresponda y efecto de cartera representativo.
- Se mantiene la exclusión de efectos inactivos, contenedores y proyecciones de cartera de los totales reales.
- Se añade una migración de actualización que recalcula y sincroniza los efectos representativos de las remesas y agrupaciones ya existentes. No modifica ni cancela asientos publicados ni pagos.

## Saldado entero tras un saldado parcial

- Se mantiene el comportamiento previsto: después de un saldado parcial, la remesa pasa a estado parcial y no ofrece el saldado entero. Si se anulan las operaciones de saldado hasta recuperar el estado pendiente y el saldo completo, vuelve a estar disponible.

## Validación

- Comprobación sintáctica de Python y XML.
- Integridad del ZIP.
- No se ha ejecutado una prueba funcional sobre una base de datos Odoo real.
