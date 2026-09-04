Sistema Web Restaurante

Sistema de gestión para restaurantes desarrollado con Django.

---

##  Instalación y configuración (Ejecutar uno por uno)

### Paso 1: Clonar el repositorio y crear entorno virtual

Abre la terminal (PowerShell o CMD del VS Code) y ejecuta:

```bash
# Clonar el repositorio
git clone https://github.com/CristhianAnderson/sistema-web-restaurante.git
cd sistema-web-restaurante

# Crear y activar entorno virtual
python -m venv venv
venv\Scripts\activate
```

> Verás `(venv)` al inicio de la línea de comandos.

### Paso 2: Instalar dependencias y crear base de datos

```bash
# Instalar dependencias
pip install -r requirements.txt
pip install xhtml2pdf   

# Crear la base de datos
python manage.py migrate
```

### Paso 3: Ejecutar el servidor

```bash
python manage.py runserver
```

### Paso 4: Abrir el proyecto

Una vez ejecutado, te aparecerá un enlace similar a este:

```
http://127.0.0.1:8000/
```
Copia el enlace que te sale en la terminal del VS Code, y pegalo en un navegador.
