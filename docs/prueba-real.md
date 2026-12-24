# Prueba real con costo controlado (en tu compu, Windows)

La idea: correr un diagnóstico de verdad gastando centavos, ver que todo anda y recién después hacer el diagnóstico completo del estudio jurídico.

## Lo que necesitás instalado

- **Python 3.11 o más nuevo.** Bajalo de python.org y, al instalar, marcá *Add python.exe to PATH*. Si después `python` no anda en la terminal, probá con `py`.
- **Git** y **Node 20 o más nuevo** (Node solo hace falta para ver el informe en la web).

## 1. Bajar el código y preparar Python

En una terminal (PowerShell o CMD):

```
cd %USERPROFILE%\Documents
git clone https://github.com/valentinojuanito/aparece.git
cd aparece\api
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Cargar las claves en `api\.env`

```
copy .env.example .env
notepad .env
```

Pegá cada clave después del `=`, sin espacios ni comillas, y guardá. El `.env` está en `.gitignore`: no se sube a GitHub. **No pegues las claves en ningún chat.**

| Clave | Dónde se saca | Antes de usarla |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | platform.claude.com, sección *API keys* | Cargá saldo en *Billing* y poné un límite de gasto mensual (por ejemplo, USD 10). |
| `OPENAI_API_KEY` | platform.openai.com, sección *API keys* | Cargá saldo y poné un límite en *Limits*. |
| `GEMINI_API_KEY` | aistudio.google.com, *Get API key* | Revisá en qué plan quedó el proyecto. |

Para la primera prueba alcanza con la de Anthropic.

## 3. Prueba de costo controlado: hasta USD 0,21

Abrí `casos\estudio-juridico.json` con el Bloc de notas y completá los campos que dicen `COMPLETAR`, tal cual figuran en Google: nombre del estudio, zona, dirección y horario. Dejá `"motores": ["claude"]` y `"max_base": 3`.

```
python scripts\primer_caso.py casos\estudio-juridico.json
```

El script muestra el costo máximo antes de preguntar nada:

```
Costo máximo estimado:
  Claude                                 5 consultas   hasta USD 0,20
  Lectura de respuestas (Claude Haiku)                 hasta USD 0,01
  Total                                                hasta USD 0,21
```

Escribí `SI` para seguir. Tarda uno o dos minutos y al final muestra el puntaje, qué negocios nombró la IA en cada respuesta y el link del informe. Si una respuesta dice ERROR, casi siempre es la clave o el nombre del modelo en el `.env`.

## 4. Ver el informe

Dejá dos terminales abiertas:

```
cd %USERPROFILE%\Documents\aparece\api
.venv\Scripts\activate
uvicorn app.main:app --port 8000
```

```
cd %USERPROFILE%\Documents\aparece\web
npm install
npm run dev
```

Abrí el link que imprimió el script (`http://localhost:3000/informe/?id=…`). El panel está en `http://localhost:3000/admin`.

## 5. Diagnóstico completo: hasta USD 0,99

Cuando la prueba ande, poné en el JSON `"motores": ["claude", "chatgpt", "gemini"]` y corré:

```
python scripts\primer_caso.py casos\estudio-juridico.json --completo
```

Son las 12 consultas del kit en los tres motores. El costo real suele ser menor que el máximo; lo ves en el panel de cada proveedor.

## Otro negocio: la tienda de suplementos

Los mismos pasos sirven para cualquier rubro: cambia el archivo del caso. Para la tienda de suplementos ya está `casos\tienda-suplementos.json` (rubro `suplementos`); completalo igual y corré los dos comandos con ese archivo. El costo máximo es el mismo: USD 0,21 la prueba y USD 0,99 el diagnóstico completo.

## Antes de mandarle el informe al estudio

- Compará dos o tres respuestas con lo que contesta la app de ChatGPT o Gemini: la API puede responder distinto.
- Revisá en el panel si la IA da bien la dirección y el horario. Si el control automático se equivocó, corregilo con los botones de "Datos que da la IA".
