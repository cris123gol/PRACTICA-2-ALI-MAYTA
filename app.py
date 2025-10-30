from flask import Flask, render_template, request, redirect, url_for, g, flash, send_file
import sqlite3
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
import io

app = Flask(__name__)
app.secret_key = "clave_secreta"
DATABASE = 'encuestas.db'

# ------------------ CONEXIÓN BASE DE DATOS ------------------
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

# Inicializar base de datos
def init_db():
    with app.app_context():
        db = get_db()
        db.executescript("""
        CREATE TABLE IF NOT EXISTS usuarios(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT,
            correo TEXT,
            rol TEXT
        );

        CREATE TABLE IF NOT EXISTS encuestas(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titulo TEXT,
            descripcion TEXT,
            fecha_creacion TEXT
        );

        CREATE TABLE IF NOT EXISTS preguntas(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            id_encuesta INTEGER,
            texto_pregunta TEXT,
            tipo TEXT,
            FOREIGN KEY(id_encuesta) REFERENCES encuestas(id)
        );

        CREATE TABLE IF NOT EXISTS respuestas(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            id_pregunta INTEGER,
            id_usuario INTEGER,
            respuesta_texto TEXT,
            valor INTEGER,
            FOREIGN KEY(id_pregunta) REFERENCES preguntas(id),
            FOREIGN KEY(id_usuario) REFERENCES usuarios(id)
        );
        """)
        db.commit()

# ------------------ RUTAS PRINCIPALES ------------------
@app.route('/')
def index():
    db = get_db()
    encuestas = db.execute("SELECT * FROM encuestas").fetchall()
    return render_template('index.html', encuestas=encuestas)

@app.route('/crear', methods=['GET', 'POST'])
def crear_encuesta():
    if request.method == 'POST':
        titulo = request.form['titulo']
        descripcion = request.form['descripcion']
        db = get_db()
        db.execute("INSERT INTO encuestas (titulo, descripcion, fecha_creacion) VALUES (?, ?, ?)",
                   (titulo, descripcion, datetime.now().strftime("%Y-%m-%d")))
        db.commit()
        flash("Encuesta creada con éxito", "success")
        return redirect(url_for('index'))
    return render_template('crear_encuesta.html')

@app.route('/encuesta/<int:id>/preguntas', methods=['GET', 'POST'])
def agregar_preguntas(id):
    db = get_db()
    encuesta = db.execute("SELECT * FROM encuestas WHERE id = ?", (id,)).fetchone()
    if request.method == 'POST':
        texto = request.form['texto_pregunta']
        tipo = request.form['tipo']
        db.execute("INSERT INTO preguntas (id_encuesta, texto_pregunta, tipo) VALUES (?, ?, ?)",
                   (id, texto, tipo))
        db.commit()
    preguntas = db.execute("SELECT * FROM preguntas WHERE id_encuesta = ?", (id,)).fetchall()
    return render_template('agregar_preguntas.html', encuesta=encuesta, preguntas=preguntas)

@app.route('/encuesta/<int:id>/responder', methods=['GET', 'POST'])
def responder(id):
    db = get_db()
    encuesta = db.execute("SELECT * FROM encuestas WHERE id = ?", (id,)).fetchone()
    preguntas = db.execute("SELECT * FROM preguntas WHERE id_encuesta = ?", (id,)).fetchall()

    if request.method == 'POST':
        nombre = request.form['nombre']
        correo = request.form['correo']
        db.execute("INSERT INTO usuarios (nombre, correo, rol) VALUES (?, ?, ?)", (nombre, correo, 'usuario'))
        user_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]

        for p in preguntas:
            respuesta = request.form.get(f"pregunta_{p['id']}")
            valor = int(request.form.get(f"valor_{p['id']}") or 0)
            db.execute("INSERT INTO respuestas (id_pregunta, id_usuario, respuesta_texto, valor) VALUES (?, ?, ?, ?)",
                       (p['id'], user_id, respuesta, valor))
        db.commit()
        flash("Respuestas enviadas correctamente", "success")
        return redirect(url_for('index'))

    return render_template('responder.html', encuesta=encuesta, preguntas=preguntas)

@app.route('/encuesta/<int:id>/resultados')
def resultados(id):
    db = get_db()
    encuesta = db.execute("SELECT * FROM encuestas WHERE id = ?", (id,)).fetchone()
    preguntas = db.execute("SELECT * FROM preguntas WHERE id_encuesta = ?", (id,)).fetchall()
    resultados = []
    for p in preguntas:
        res = db.execute("SELECT AVG(valor) as promedio, COUNT(*) as total FROM respuestas WHERE id_pregunta = ?", (p['id'],)).fetchone()
        resultados.append({'pregunta': p['texto_pregunta'], 'promedio': res['promedio'], 'total': res['total']})
    return render_template('resultados.html', encuesta=encuesta, resultados=resultados)

# ------------------ NUEVAS FUNCIONALIDADES ------------------

# 🟡 Editar encuesta
@app.route('/encuesta/<int:id>/editar', methods=['GET', 'POST'])
def editar_encuesta(id):
    db = get_db()
    encuesta = db.execute("SELECT * FROM encuestas WHERE id = ?", (id,)).fetchone()
    if not encuesta:
        flash("Encuesta no encontrada", "danger")
        return redirect(url_for('index'))

    if request.method == 'POST':
        nuevo_titulo = request.form['titulo']
        nueva_descripcion = request.form['descripcion']
        db.execute("UPDATE encuestas SET titulo = ?, descripcion = ? WHERE id = ?", (nuevo_titulo, nueva_descripcion, id))
        db.commit()
        flash("Encuesta actualizada correctamente", "success")
        return redirect(url_for('index'))

    return render_template('editar_encuesta.html', encuesta=encuesta)

# 🔴 Eliminar encuesta
@app.route('/encuesta/<int:id>/eliminar')
def eliminar_encuesta(id):
    db = get_db()
    db.execute("DELETE FROM encuestas WHERE id = ?", (id,))
    db.execute("DELETE FROM preguntas WHERE id_encuesta = ?", (id,))
    db.commit()
    flash("Encuesta eliminada correctamente", "danger")
    return redirect(url_for('index'))

# 📄 Exportar todas las respuestas de una encuesta en PDF
@app.route('/encuesta/<int:id>/exportar_pdf')
def exportar_pdf(id):
    db = get_db()
    encuesta = db.execute("SELECT * FROM encuestas WHERE id = ?", (id,)).fetchone()
    preguntas = db.execute("SELECT * FROM preguntas WHERE id_encuesta = ?", (id,)).fetchall()
    if not encuesta:
        flash("Encuesta no encontrada", "danger")
        return redirect(url_for('index'))

    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    p.setFont("Helvetica-Bold", 16)
    p.drawString(50, height - 50, f"Respuestas de la encuesta: {encuesta['titulo']}")
    y = height - 100
    p.setFont("Helvetica", 12)

    for preg in preguntas:
        p.drawString(50, y, f"Pregunta: {preg['texto_pregunta']}")
        y -= 20
        respuestas = db.execute("""
            SELECT u.nombre, u.correo, r.respuesta_texto, r.valor
            FROM respuestas r
            JOIN usuarios u ON r.id_usuario = u.id
            WHERE r.id_pregunta = ?
        """, (preg['id'],)).fetchall()

        if not respuestas:
            p.drawString(70, y, "Sin respuestas registradas.")
            y -= 25
        else:
            for r in respuestas:
                if y < 80:
                    p.showPage()
                    p.setFont("Helvetica", 12)
                    y = height - 100
                p.drawString(70, y, f"- {r['nombre']} ({r['correo']}): {r['respuesta_texto']} [valor: {r['valor']}]")
                y -= 15
        y -= 10

    p.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True, download_name=f"{encuesta['titulo']}_respuestas.pdf", mimetype='application/pdf')

# ------------------------------------------------------------
if __name__ == '__main__':
    init_db()
    app.run(debug=True)
