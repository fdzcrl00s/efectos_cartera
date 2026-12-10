# Versión 5.2.1

## Rendimiento y fiabilidad del saldado parcial de remesas
- Se agrupa la creación de pagos auxiliares y de históricos por lotes para reducir ciclos ORM en remesas grandes.
- Se indexan las líneas de contrapartida por efecto para evitar recorrer todas las líneas del asiento una vez por cada efecto.
- Se serializan los saldados de una misma remesa o agrupación con un bloqueo transaccional y se refrescan los estados tras adquirirlo, evitando operaciones simultáneas duplicadas.
- Se evita recalcular repetidamente el saldo pendiente de cada efecto de una remesa cuyo asiento inicial ya está publicado.
- Se agrupa la actualización del estado e histórico de efectos individuales.

## Fix1 — conciliación automática del saldo contable existente
- La creación del efecto manual sigue siendo exclusivamente operativa: no genera asientos contables.
- Al saldar un efecto manual, el módulo busca el apunte abierto ya contabilizado usando compañía, cuenta destino, tercero, moneda, sentido del saldo e importe.
- Si existe una única línea compatible, el pago se concilia contra ella, admitiendo pagos parciales.
- Si no hay coincidencia o hay varias líneas posibles, se detiene el saldado con un mensaje explicativo; no se elige una línea arbitrariamente ni se contabiliza un pago sin la conciliación esperada.

## Alta manual de efectos
- Se propone automáticamente el primer diario bancario/de caja de la compañía que tenga cuenta de liquidez.
- La cuenta bancaria del diario se muestra como dato de solo lectura y se sincroniza al cambiar el diario.
- Se mantiene la cuenta destino contable como selector de cuentas conciliables del plan contable, también visible y obligatoria en empleados/tributos.
- Los tres accesos (clientes, proveedores y empleados/tributos) comparten el mismo formulario y reglas; se expone el apunte contable de origen opcional para permitir el saldado individual con conciliación directa.
- La cuenta bancaria del efecto deja de ser editable/redundante: se deriva automáticamente del diario bancario seleccionado y no se muestra como selector independiente.

## Listado
- Se mantiene el orden numérico descendente por Nº Efecto (`effect_number_sort desc, id desc`) tanto en el modelo como en las vistas de lista.
