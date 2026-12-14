# NutriTrack AI

Base funcional y dockerizada de una aplicación web para el seguimiento de
alimentación, actividad y objetivos nutricionales. La implementación sigue
[`project-spec.md`](./project-spec.md) y avanza estrictamente por fases.

## Estado actual

La Fase 17 lleva el diario a Claude:

- Conector MCP en `PUBLIC_URL/mcp`. Desde claude.ai se manda la foto del plato,
  Claude estima alimentos, cantidades y macros, y lo guarda sin pasar por el
  formulario. El estimador de la app sigue ahí, pero ya no hace falta.
- Si no se dice qué comida es, se deduce de la hora en el reloj de la cuenta:
  desayuno de 5 a 11:30, comida hasta las 15:30, tentempié hasta las 19:30,
  cena después y tentempié de madrugada. Una hora suelta es siempre de hoy: si
  todavía no ha llegado, la herramienta lo rechaza en vez de pasarla a ayer en
  silencio, salvo que se marque como comida planificada (`planned=true`). Para
  otro día se da la fecha completa.
- Las calorías tienen que cuadrar con los macros también aquí: si no, no se
  guarda nada y Claude recibe qué alimento falla para corregirlo.
- Pasos del día, a partir de una captura de Google Fit o del reloj. Con pasos,
  la vida diaria se calcula con ellos (1,2 × reposo más 0,0004 kcal por kilo y
  paso a partir de 2.500) en lugar del nivel de actividad del perfil, que era
  una suposición de eso mismo. Sumar los dos contaría dos veces el andar.
- Los paseos no se registran como ejercicio cuando hay pasos; los
  entrenamientos sí, con las kcal que muestre la app.
- Los pasos dados durante un entreno (`steps` en `log_exercise`) se descuentan
  de los del día antes de calcular la vida diaria: el reloj los cuenta en el
  total y el entreno ya los paga. Se calcula al leer, así que da igual el orden
  y borrar el entreno los devuelve.
- Sueño desde la captura del reloj: la noche cuenta para el día en que termina
  y una segunda lectura de la misma mañana sustituye a la primera. Las fases que
  dé el reloj se guardan como nota.
- Recetas: los platos habituales se guardan una vez, con los ingredientes en
  crudo y las raciones que salen, y se apuntan después por raciones o por gramos
  sin volver a estimarlos. Los gramos solo se admiten si se conoce el peso del
  plato ya cocinado, porque cocinar cambia el agua y los gramos en crudo no
  sirven para repartir.
- Claude puede leer cualquier día, corregir una comida sin borrarla
  (`update_meal`: hora, tipo, nota o alimentos, con la misma id) y borrar lo que
  registró por error.
- `get_range` resume hasta 31 días (o una semana: «esta», «pasada») en una
  fila por día, con totales, medias y recuentos.
- Los relojes dan dos cifras por entreno; `calories_kind` dice si es la total
  (se le resta el reposo de esos minutos) o la activa (cuenta tal cual).
- Días incompletos: un día pasado sin comida y cena, o con menos de tres
  comidas, no tiene balance, porque sería un hueco y no un déficit. La persona
  puede marcarlo al revés con `set_day_status`. Las medias de comida y balance
  de `get_range` solo cuentan los días completos.
- Peso con `log_weight`: uno por día (otro el mismo día lo sustituye), y
  responde con la tendencia suavizada en lugar de la cifra suelta. `get_day`
  y `get_range` muestran el peso de cada día y el cambio de la semana.
- Reintentos sin duplicados: `log_meal`, `log_recipe` y `log_exercise` aceptan
  un `request_id`. Repetir la llamada con el mismo no guarda nada nuevo, pase el
  tiempo que pase; con otro, se guarda siempre, porque repetir plato es normal.
  Usar un `request_id` para algo distinto da error en vez de perderse. Sin
  `request_id` solo se descarta lo idéntico, a la misma hora y enviado hace menos
  de 30 segundos, y `allow_duplicate=true` lo guarda igualmente. Cuando se
  descarta algo, la respuesta lo dice: `already_saved`, `discarded_because` y
  `note`.
- Hábitos en lote: `log_recipe_batch` apunta una receta guardada a las mismas
  horas en varios días (hasta 62 comidas), sin duplicar las que ya estén.
- Lo que dan el reloj y las básculas va en campos propios y no en notas:
  - Sueño: tiempo dormido, fases, despertares, FC, regularidad y la valoración
    del reloj. `get_day` da las horas en la cama y las dormidas.
  - Ejercicio: FC, zonas, efecto, carga, recuperación y lo que grabó el reloj,
    aparte de lo que de verdad duró la clase (`adjusted`). `update_exercise`
    corrige uno sin borrarlo. `get_range` suma la carga y los minutos en zonas
    altas por semana.
  - Peso: grasa, músculo, agua, grasa visceral y basal de la báscula de
    bioimpedancia.
- Cada alimento dice de dónde salen sus cifras (`label`, `weighed`, `estimated`
  o `recipe`) y el día da el % de kcal de cada origen. Lo leído de una etiqueta
  se guarda como producto por 100 g y `find_product` lo encuentra.
- Incidencias del día (`log_event`: calambre, despertar nocturno, dolor…) y
  agua (`log_water`), con su total y su recuento en `get_range`.
- Acceso con OAuth propio: claude.ai se registra solo, la persona aprueba en
  «Conectar con Claude» con su sesión de siempre, y solo se guardan hashes.
- IA a elegir: en el perfil, cada persona guarda su clave de OpenAI, Anthropic
  (Claude) o xAI (Grok) y elige cuál usar por defecto, con el modelo que
  quiera. La usan el estimador de comidas, el resumen semanal y la búsqueda de
  METs. Cada clave se comprueba con el proveedor antes de guardarla, se cifra
  (`AI_KEYS_SECRET`, o una derivada de `JWT_SECRET_KEY`) y no se vuelve a
  mostrar. Sin clave propia se usa la de OpenAI del servidor, si la hay.
- Cuando la IA falla se dice por qué: clave rechazada, sin saldo, límite de
  peticiones, modelo desconocido o proveedor caído.

Para conectarlo: `PUBLIC_URL` en `.env` con la dirección HTTPS pública y, en
claude.ai, *Settings → Connectors → Add custom connector* con
`PUBLIC_URL/mcp`.

La Fase 16 incluye, además de todo lo anterior:

- El formulario avisa mientras escribes cuando las calorías de un alimento y sus
  macros no cuadran, con la cifra que sale de sumarlos. El aviso ya existía en la
  estimación y en el diario, pero no donde se corrige.
- El estimador conoce las medidas de aquí: caña 200 ml, quinto 200, tercio 330,
  jarra 500, copa de vino 150, chupito 40. Antes daba una caña por 115 ml y tres
  cañas se quedaban en 150 kcal.
- Y se le exige que sus propios números cuadren: la energía que declara tiene que
  coincidir con 4/4/9/7 antes de contestar.

- Lo que se añade pertenece al día que se está mirando. Al retroceder al
  miércoles y pulsar «Añadir comida», el formulario abre en miércoles y lo dice
  en la cabecera; al guardar, el diario se queda en miércoles en lugar de saltar
  a hoy. Lo mismo con el ejercicio y con el sueño.
- El día viaja en la dirección, así que sobrevive a una recarga y a volver de
  hacer una foto.
- Resumen semanal escrito con IA a partir de lo comido, lo dormido y lo movido
  en esos siete días.
- La semana se navega como un calendario: la tira de días lleva sus flechas para
  ir a la semana anterior y volver, y el resumen es siempre el de la semana que
  se está mirando.
- Mientras la semana corre, el resumen se puede volver a generar: describe algo
  que todavía está cambiando.
- Cuando la semana termina, su resumen queda fijado con las cifras que lo
  acompañan. Un resumen que se recalculara después dejaría de coincidir con lo
  que dice, y sin una versión fija no hay nada con lo que comparar la semana
  siguiente.
- Solo se compara contra una semana que a su vez tenga resumen. Sin ella, se
  dice que todavía no hay con qué comparar en lugar de inventarlo.
- Las medias se hacen sobre los días que tienen ese dato, no sobre siete: tres
  días anotados de siete no son una semana de ayuno.
- Los días que aún no han llegado se marcan como tales, para que el resumen no
  los cuente como días sin registrar.
- Las cifras se redondean antes de llegar al modelo, que así no puede repetir
  decimales como si la comida se hubiera pesado.
- El resumen describe lo que pasó. No diagnostica, no lee el peso de una sola
  semana como grasa, y no receta dietas, cifras de calorías ni pesos objetivo.
- El resumen explica por qué la báscula va como va: la app calcula qué cambio de
  peso implicaba el balance registrado y lo compara con la tendencia real. Cuando
  no coinciden, lo dice y explica por qué suele pasar, que casi siempre es lo
  comido subestimado y no la báscula estropeada.
- El alcohol se registra aparte: 7 kcal por gramo, que no es ninguno de los tres
  macronutrientes. Sin él, una cerveza parecía energía salida de la nada y saltaba
  el aviso de macros sobre una cifra que estaba bien.
- El estimador rellena los gramos de alcohol de lo que se bebe, y el resumen dice
  qué supuso esa semana. En una semana sin alcohol no se menciona.
- El resumen termina con entre dos y cuatro cosas concretas que mejorar, sacadas
  de las cifras de esa semana: días sin anotar, noches sin registrar, cómo quedó
  repartido el entrenamiento.

La Fase 15 aportó el objetivo diario:

- El día en curso deja de anunciar un déficit: se ha gastado un día entero y
  comido solo una parte, así que esa resta no es un balance todavía.
- Objetivo diario de calorías en el perfil, opcional. Con él, el titular pasa a
  ser lo que queda por comer, contando lo que el entrenamiento ha ganado.
- Sin objetivo, el titular dice lo que se lleva comido y ofrece fijar uno.
- Un día ya terminado sigue mostrando su déficit o superávit, que ahí sí
  compara dos cosas comparables.

La Fase 14 aportó la edición:

- Se puede corregir lo registrado: comidas, sesiones de ejercicio y noches.
  Cada tarjeta del diario lleva su enlace de edición.
- El formulario de alta hace de editor con los datos ya rellenados, así que no
  hay dos pantallas que puedan divergir.
- Al corregir una comida desaparecen el estimador y la lista de repeticiones:
  esas herramientas añaden alimentos, que no es lo que busca quien viene a
  arreglar una equivocación.
- Editar una comida no toca el borrador del navegador, que pertenece a la
  comida que se está escribiendo.

La Fase 13 aportó el sueño:

- Registro de sueño: a qué hora se acostó, a qué hora se levantó, qué tal
  durmió y notas.
- La noche se archiva en el día en que termina, que es al que afecta y en el que
  se mira, no en la tarde en que empezó.
- Acostarse antes de medianoche se entiende sin preguntar: la noche empieza el
  día anterior.
- No se estima nada del sueño. Se guardan las horas tal y como se escriben.

La Fase 12 aportó el histórico:

- El panel deja de estar clavado en hoy: se puede retroceder día a día y ver la
  comida, el ejercicio, el balance y el ayuno de cualquier jornada.
- El día que se está mirando va en la dirección, así que sobrevive a una recarga
  y se puede compartir o guardar como marcador.
- Tira de la semana natural, de lunes a domingo, con la comida y el ejercicio de
  cada día para compararlos de un vistazo y saltar a cualquiera.
- La tira sigue al día que se está mirando, así que retroceder a la semana
  pasada trae su semana entera. Los días que aún no han llegado se muestran
  apagados y no se pueden abrir.

La Fase 11 aportó el ayuno:

- Tiempo de ayuno, medido como el hueco entre la última comida y la primera del
  día siguiente. No se registra a mano: ese dato ya lo describen las horas de
  las comidas, y pedirlo otra vez solo invitaría a que se contradijeran.
- Mientras no se haya comido nada en el día, el ayuno se muestra en curso y
  cuenta hasta ahora, o hasta la medianoche del día consultado si ya pasó.

La Fase 10 aportó el balance calórico:

- Balance calórico del día: comida frente a gasto total, con el gasto en reposo
  estimado por Mifflin-St Jeor a partir de estatura, peso, edad y sexo.
- El factor de actividad diaria excluye los entrenamientos a propósito, porque
  esos se registran uno a uno y se suman aparte. Un factor de manual los
  contaría dos veces, y por eso las opciones describen cómo es el día de la
  persona y no cuántas veces entrena a la semana.
- Del entrenamiento solo se suma lo que gasta por encima del reposo: un MET de 1
  es estar en reposo, así que la cifra de una sesión ya lleva dentro el reposo de
  esos minutos, y la vida diaria cubre las 24 horas.
- Mientras falte estatura, peso o fecha de nacimiento, el panel dice que todavía
  no puede decirlo en vez de llamar déficit a la comida menos el ejercicio.

La Fase 9 aportó el peso y el perfil:

- Perfil con estatura, peso objetivo, fecha de nacimiento, sexo para la
  estimación metabólica, nivel de actividad y objetivo principal.
- Registro de peso diario con una tendencia suavizada, que cierra cada día una
  décima parte de la distancia hasta la lectura. La báscula recoge agua y comida
  además de grasa, y la tendencia es lo que separa una cosa de la otra.
- Gráfica con las lecturas, la tendencia y la línea del objetivo, y cambio a 7 y
  30 días calculado sobre la tendencia, no sobre la última pesada.
- Fecha estimada para alcanzar el objetivo, prolongando el ritmo de las últimas
  cuatro semanas, dibujada en la gráfica hasta cruzar la línea del objetivo. Se
  presenta como prolongación de un hábito y no como una promesa, y dice cuándo
  no puede dar una fecha: sin objetivo, con la tendencia plana, yendo en
  dirección contraria o con la fecha a años de distancia.
- IMC estimado a partir de la tendencia y la estatura, presentado como
  estimación y sin decir nada sobre la composición corporal.
- El último peso registrado alimenta la estimación de gasto del ejercicio, que
  ya no necesita que se escriba el peso en su formulario: solo se pide la
  primera vez, cuando el perfil todavía no lo sabe.
- La tabla de METs reconoce el comienzo de la palabra, de modo que caminar,
  caminata y caminando caen en el mismo sitio, y no confunde «recorrido» con
  correr.
- Una caminata en cuesta se estima como lo que es: subir cuenta más que andar en
  llano, y no se aplica a actividades que ya están valoradas alto.
- Para una actividad que la tabla de METs no cubre se consulta a OpenAI solo
  ese valor, se comprueba que caiga en un rango posible y se recuerda. La
  aritmética se queda aquí: al modelo se le pregunta cuánto cuesta una
  actividad, nunca que multiplique.

La Fase 8 aportó el ejercicio:

- Registro de ejercicio con actividad, duración, intensidad, notas y hora.
- El gasto se estima a partir de la actividad, la intensidad, el tiempo y el
  peso corporal, y se guarda también la cifra que aporte la persona, que es la
  que cuenta para el día.
- Sin peso no se estima nada: el gasto depende del cuerpo que se mueve. El peso
  que se indique en una sesión se recuerda para las siguientes.
- El resumen del día muestra el ejercicio y la comida menos el ejercicio. No es
  un déficit: falta conocer el gasto en reposo, que llegará con el perfil.

La Fase 7 aportó los platos compuestos:

- Las estimaciones se acumulan: se describe un alimento tras otro y todos se
  suman al mismo plato, en vez de sustituirse.
- Buscador de comidas anteriores en la pantalla de alta, para repetir un plato
  habitual sin volver a describirlo ni pagar otra estimación.
- La búsqueda ofrece cada combinación de alimentos una sola vez, aunque se haya
  comido muchas veces.

La Fase 6 aportó la lectura de etiquetas:

- Junto a la descripción se puede adjuntar una foto de la tabla nutricional o
  del plato tal y como se sirve, y el modelo distingue cuál de las dos es.
- Con foto del plato solo se nombra lo que se ve: si no se aprecia el aceite o
  la salsa, se pregunta en vez de darlo por hecho, y la cantidad se juzga
  comparándola con algo del encuadre.
- Una foto basta por sí sola: no hace falta escribir nada si el plato habla.
- Desde el móvil se puede hacer la foto en el momento o elegir una imagen ya
  guardada, con vista previa antes de enviarla.
- La foto se reduce en el navegador antes de subirla, de modo que una
  fotografía de móvil no choque con el límite de subida.
- Lo que se está escribiendo se conserva fuera de la página durante dos horas,
  porque el navegador del móvil suele descartarla mientras se usa la cámara.
  Se borra al guardar la comida y al cerrar sesión.
- La foto no se guarda: se envía al proveedor para leerla y se descarta.
- Se aceptan JPEG, PNG y WebP hasta `MAX_UPLOAD_MB`, comprobando el contenido
  del archivo y no su nombre ni el tipo declarado.
- Una estimación con foto no reutiliza la que se hizo solo con palabras.

La Fase 5 aportó la estimación escrita:

- Estimación de una comida a partir de una descripción escrita: «un café con
  nata» devuelve alimentos, cantidades y macronutrientes.
- Cada alimento llega con su nivel de confianza y con los supuestos que se han
  hecho, además de preguntas para afinar la estimación.
- Nada se guarda hasta que la persona revisa y confirma los valores.
- Los totales se suman en el servidor a partir de los alimentos, nunca se toman
  del modelo.

Para usar la estimación hay que definir `OPENAI_API_KEY` y `OPENAI_MODEL` en
`.env`. Sin esos valores el resto de la aplicación funciona con normalidad y el
formulario indica que el estimador no está disponible.

La Fase 4 aportó el registro de comidas:

- Registro manual de comidas con tantos alimentos como haga falta.
- Diario diario con el desglose de cada comida y los totales del día.
- Los totales se calculan siempre a partir de los alimentos; nunca se
  aceptan desde la petición.
- Cada alimento se contrasta contra sus propios macronutrientes: si las
  calorías declaradas y lo que suman proteínas, grasas e hidratos difieren más
  de un 10 %, se avisa antes de guardar y en el diario. Una de las dos cifras
  está mal, y sin el aviso el error entra en el balance del día.
- Cada comida se archiva en el día natural de la zona horaria de la cuenta,
  de forma que una cena pasada la medianoche no cae en la víspera.
- Consultas siempre limitadas a la persona propietaria: la comida de otra
  cuenta es indistinguible de una que no existe.

La Fase 3 aportó la autenticación:

- Registro e inicio de sesión con correo electrónico y contraseña.
- Contraseñas protegidas con Argon2 y tokens de acceso JWT de vida corta.
- Tokens de refresco opacos guardados como hash, rotados en cada uso y con
  detección de reutilización que revoca todas las sesiones del usuario.
- Inicio de sesión con Google mediante OAuth 2.0 y estado de un solo uso en
  Redis.
- Formularios de registro e inicio de sesión validados con Zod, y un panel
  privado accesible solo con sesión iniciada.

La Fase 2 aportó la base sobre la que se apoya:

- FastAPI con endpoints de vida y disponibilidad.
- React, TypeScript y Vite con una interfaz inicial en español.
- MariaDB y Redis con almacenamiento persistente local.
- Nginx como punto de entrada y reverse proxy.
- n8n preparado para automatizaciones futuras.
- phpMyAdmin para administrar MariaDB en desarrollo.
- Configuración centralizada mediante `.env` y health checks de los servicios.
- Persistencia asíncrona con SQLAlchemy 2 y MariaDB.
- Alembic con la migración inicial de usuarios, perfiles, identidades y tokens.
- Roles `user` y `admin`, repositorio y capa de servicio de usuarios.

El perfil de usuario y el archivo de fotografías junto a la comida
pertenecen a fases posteriores.

Para habilitar el acceso con Google se deben definir `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET` y `GOOGLE_REDIRECT_URI` en `.env`. Sin esos valores el
resto de la autenticación funciona con normalidad y el proveedor responde que
no está disponible.

## Requisitos

- Docker Engine con Docker Compose v2 o posterior.
- `curl` para ejecutar el script de comprobación desde el host.
- Puertos libres `80`, `3000`, `8000`, `5679` y `8081`, o valores alternativos
  configurados en `.env`.

No se necesita instalar Python, Node.js, MariaDB ni Redis en el host.

## Puesta en marcha

1. Crea la configuración local:

   ```bash
   cp .env.example .env
   ```

2. Sustituye en `.env` las contraseñas y claves marcadas como valores de
   reemplazo. En esta fase, OpenAI y Google OAuth pueden quedar vacíos.

3. Construye e inicia la aplicación:

   ```bash
   docker compose up --build -d
   ```

4. Comprueba el estado de los contenedores y los endpoints:

   ```bash
   docker compose ps
   ./scripts/check-health.sh
   ```

La primera construcción descarga las imágenes y dependencias, por lo que puede
tardar varios minutos.

## URLs de desarrollo

| Servicio | URL predeterminada |
| --- | --- |
| Aplicación mediante Nginx | <http://localhost> |
| Frontend Vite directo | <http://localhost:3000> |
| API y documentación | <http://localhost:8000/api/v1/docs> |
| Disponibilidad de la API | <http://localhost/api/v1/health/ready> |
| n8n | <http://localhost:5679> |
| phpMyAdmin | <http://localhost:8081> |

Para acceder a phpMyAdmin se utilizan `MARIADB_USER` y `MARIADB_PASSWORD`; el
servidor es `mariadb`.

## Comandos habituales

Ver logs agregados:

```bash
docker compose logs -f
```

Ver los logs de un único servicio:

```bash
docker compose logs -f backend
```

Ejecutar las comprobaciones del backend:

```bash
docker compose exec backend pytest
docker compose exec backend ruff check app tests alembic
docker compose exec backend mypy app
docker compose exec backend alembic current
docker compose exec backend alembic check
```

Comprobar y compilar el frontend:

```bash
docker compose exec frontend npm run typecheck
docker compose exec frontend npm run build
```

Detener los contenedores sin borrar los datos:

```bash
docker compose down
```

## Configuración

`.env.example` documenta todas las variables disponibles. `.env` contiene la
configuración local y está excluido de Git. Los nombres de contenedor y red usan
`PROJECT_PREFIX`; los puertos públicos, URLs, credenciales, proveedores externos
y límites también se configuran sin modificar código.

Los datos persistentes se guardan bajo `./volumes`:

```text
volumes/
├── mariadb/
├── n8n/
├── redis/
└── uploads/
```

MongoDB permanece desactivado porque la especificación lo define como opcional.

## Configuración de producción preliminar

El override construye imágenes sin montar el código fuente:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d
```

Antes de utilizarlo fuera de un entorno local se deben definir secretos reales,
URLs públicas y políticas de despliegue. El endurecimiento completo de producción
forma parte de la Fase 10.

## Arquitectura de la Fase 1

```text
Browser
  └── Nginx (:80)
      ├── React/Vite (:5173 interno)
      └── FastAPI (:8000 interno)
          ├── MariaDB (:3306 interno)
          └── Redis (:6379 interno)

n8n (:5679) y phpMyAdmin (:8081) se publican como herramientas independientes.
```

El backend mantiene las rutas HTTP, servicios y repositorios separados. El
frontend centraliza el cliente HTTP, valida las respuestas externas y gestiona el
estado remoto con TanStack Query.

## Aviso

Los valores nutricionales, el gasto calórico y el balance de calorías son
estimaciones. Esta aplicación no sustituye el consejo de un médico o dietista-
nutricionista colegiado.
