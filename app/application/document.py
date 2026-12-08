import datetime, shutil
from html import escape
from pypdf import PdfReader, PdfWriter
from app import data as dl, application as al, app, db
import sys, inspect, os, io
from flask import send_from_directory, send_file
from flask_login import current_user

# logging on file level
import logging
from app import MyLogFilter, top_log_handle

log = logging.getLogger(f"{top_log_handle}.{__name__}")
log.addFilter(MyLogFilter())

import base64, subprocess, tempfile
from pathlib import Path

# Document capture: scan (take or upload a photo), copy-paste (from a print-screen) or form (fill out a form)
# Scan and copy-paste is a photo of the document
# Creator: staff or parent (could be student in case of medisch attest)
# Types of documents:
#               medisch attest | ouderattest | code-R | code-P
# scan        |    S / P       |    S        |    S   |   S
# copy-paste  |    S           |    S        |    S   |   S
# form        |    X           |    P        |    X   |   X

DAY_PART_LABELS = {'whole_day': 'Hele dag', 'am': 'Voormiddag (AM)', 'pm': 'Namiddag (PM)'}


def normalize_day_part(nbr_days, day_part='whole_day'):
    if day_part not in DAY_PART_LABELS:
        raise ValueError('Ongeldig dagdeel')
    if nbr_days < 1:
        raise ValueError('Aantal dagen moet minstens 1 zijn')
    return day_part if nbr_days == 1 else 'whole_day'


def day_part_description(document):
    return DAY_PART_LABELS.get(document.day_part, 'Hele dag') if document.nbr_days == 1 else ''


def __make_unique_document_name(filename):
    document_path = Path("documents") / filename
    if not document_path.exists():
        return filename

    stem = document_path.stem
    suffix = document_path.suffix
    counter = 1
    while True:
        unique_filename = f"{stem}-{counter}{suffix}"
        if not (document_path.parent / unique_filename).exists():
            return unique_filename
        counter += 1

def __document_filename(student, document_type, from_day):
    label = app.config["DOCUMENT_TYPE_LABELS"].get(document_type, document_type)
    filename = f"{student.naam}{student.voornaam}-{student.klasgroep}-{label}-{from_day}.pdf"
    return filename.replace(" ", "").replace(":", "-").replace("/", "-").replace("\\", "-")


def __image_data_uri(image_bytes, mimetype):
    return f"data:{mimetype};base64,{base64.b64encode(image_bytes).decode('ascii')}"


# Get the image(s) from the PDF
def __pdf_images(path):
    images = []
    with path.open("rb") as source:
        for page in PdfReader(source).pages:
            for image in page.images:
                # Encode the decoded pixels losslessly for the new PDF.
                with io.BytesIO() as png:
                    mode = "RGBA" if "A" in image.image.getbands() or "transparency" in image.image.info else "RGB"
                    image.image.convert(mode).save(png, format="PNG")
                    images.append(__image_data_uri(png.getvalue(), "image/png"))
    return images


def __write_pdf(html, output_path):
    with tempfile.TemporaryDirectory() as tmpdir:
        html_path = Path(tmpdir) / "index.html"
        html_path.write_text(html, encoding="utf-8")
        weasy_bin = shutil.which("weasyprint") if "linux" in sys.platform else r"C:\Program Files\weasyprint\weasyprint.exe"
        subprocess.run([weasy_bin, str(html_path), str(output_path)], check=True)


def __render_scan(document, student, images, output_path):
    from_day = document.from_day
    till_day = from_day + datetime.timedelta(days=document.nbr_days - 1)
    title = app.config["DOCUMENT_TYPE_LABELS"].get(document.document_type, document.document_type)
    student_details = escape(f"{student.naam} {student.voornaam} {student.klasgroep}")
    photos = "\n".join(f'<img src="{data_uri}" alt="">' for data_uri in images)
    html = f"""
        <!doctype html>
        <html>
            <head>
                <meta charset="utf-8">
                <style>
                    @page {{ size: A4; margin: 5mm; }}
                    html, body {{ margin: 0; padding: 0; }}
                    img {{ display: block; max-width: 75%; max-height: 255mm; }}
                </style>
            </head>
            <body>
                <b>{escape(title)}</b><br>
                {student_details} {from_day} - {till_day} {day_part_description(document)}<br>
                {photos}
            </body>
        </html>
        """
    __write_pdf(html, output_path)


def __pdf_from_scan(request, document, student):
    files = request.files.getlist("attachment_file")
    file = files[0]  # file is a werkzeug.FileStorage object
    if app.config["LOG_LEVEL"] == "DEBUG":
        imagesize = file.stream.seek(0, 2)
        log.debug(f'{inspect.currentframe().f_code.co_name}: id: {student.informatnummer}, JPG-size: {imagesize}')
        file.stream.seek(0)
    file_parts = file.filename.split(".")
    if len(file_parts) < 2:
        log.error(f'{inspect.currentframe().f_code.co_name}: document without extension')
        return {"status": "error", "msg": "Bijlage moet een extensie hebben"}
    if not file.mimetype.startswith("image/"):
        log.error(f'{inspect.currentframe().f_code.co_name}: only images allowed')
        return {"status": "error", "msg": "Bijlage mag alleen een beeldbestand zijn"}
    img_bytes = file.read()
    file.stream.seek(0)
    data_uri = __image_data_uri(img_bytes, file.mimetype)
    __render_scan(document, student, [data_uri], Path("documents") / document.name)
    log.info(f'{inspect.currentframe().f_code.co_name}: saved document "{document.name}", (type) {file.content_type}, (student) {student.username}')
    return {"status": "ok", "msg": "Attest opgeslagen", "document": document.to_dict()}

def __pdf_from_form(document, student, output_path):
    # filled in form -> generate pdf
    from_day = document.from_day
    nbr_days = document.nbr_days
    till_day_date = from_day + datetime.timedelta(days=(nbr_days- 1))
    till_day = till_day_date.strftime("%Y-%m-%d")
    html = f"""
        <!doctype html>
        <html>
            <head>
                <meta charset="utf-8">
                <style>
                      @page {{ size: A4; margin: 5mm; }}      /* set page size/margins as you like */
                      html, body {{ margin: 0; padding: 0; }}
                      img {{ width: 75%; height: 75%; }}
                </style>
            </head>
            <body style="font-size: xx-large;">
                <h1><b>Ouderattest bij ziekte</b></h1>
                <b>Datum:</b> {str(document.timestamp)[:19]}<br>
                <b>Naam:</b> {escape(student.naam)}<br>
                <b>Voornaam:</b> {escape(student.voornaam)}<br>
                <b>Klas:</b> {escape(student.klasgroep or "")}<br>
                <b>Was afwezig wegens ziekte op:</b> {from_day if nbr_days == 1 else ""} {day_part_description(document)}<br>
                <b>Was afwezig wegens ziekte vanaf:</b> {from_day if nbr_days > 1 else ""}<br>
                <b>Tot en met:</b> {till_day if nbr_days > 1 else ""}<br>
                <b>Naam van de ouder:</b> {escape(document.co_account or "")}<br>
            </body>
        </html>
        """
    __write_pdf(html, output_path)

def add(request):
    try:
        document_type = request.form.get("document_type")
        document_scan = request.form.get("document_scan", False) == "true" # photo, i.e. scan, upload or copy-paste
        username = request.form.get("username")
        coaccount_nbr = int(request.form.get("coaccount_nbr"))
        if getattr(current_user, "level", 0) >= 3:
            coaccount_nbr = 5
        elif username != current_user.username or coaccount_nbr == 5:
            return {"status": "warning", "msg": "Sorry, geen toegang!"}
        from_day = request.form.get("from_day")
        nbr_days = int(request.form.get("nbr_days"))
        day_part = normalize_day_part(nbr_days, request.form.get('day_part', 'whole_day'))

        student = dl.student.get(("username", "=", username))
        if student:
            # 5 is a special case where staff adds a document
            if coaccount_nbr == 5:
                coaccount_name = current_user.username
            else:
                coaccount = dl.models.get(dl.coaccount.Coaccount, [('username', "c=", username), ('coaccount_nbr', "=", coaccount_nbr)])
                coaccount_name = coaccount.coaccount_name
            if document_type not in app.config["DOCUMENT_TYPE_LABELS"]:
                return {"status": "error", "msg": "Ongeldige attestsoort"}
            filename = __make_unique_document_name(__document_filename(student, document_type, from_day))
            document = dl.document.add({
                "document_type": document_type,
                "co_account": coaccount_name,
                "timestamp": datetime.datetime.now(),
                "naam_voornaam": student.naam + " " + student.voornaam,
                "username": student.username,
                "roepnaam": student.roepnaam,
                "klasgroep": student.klasgroep,
                "school": student.schoolcode,
                "schooljaar": al.common.get_current_schoolyear(),
                "nbr_days": nbr_days,
                "day_part": day_part,
                "from_day": from_day,
                "name": filename
            })
            if document:
                if document_scan:
                    return __pdf_from_scan(request, document, student)
                __pdf_from_form(document, student, Path("documents") / document.name)
                return {"status": "ok", "msg": "Attest opgeslagen", "document": document.to_dict()}
            log.error(f'{inspect.currentframe().f_code.co_name}: Could not save document')
            return {"status": "error", "msg": "Fout, document niet opgeslagen"}
    except Exception as e:
        log.error(f'{inspect.currentframe().f_code.co_name}: {e}')
        return {"status": "error", "msg": str(e)}

def update(params):
    new_path = None
    try:
        params = dict(params)
        document_id = params.pop("id")
        pdf_fields = {"document_type", "from_day", "nbr_days", "day_part"}
        if params.keys() - (pdf_fields | {"processed", "info"}):
            return {"status": "error", "msg": "Ongeldige attestvelden"}
        staff = (getattr(current_user, "level", 0) or 0) >= 3
        if not staff and params.keys() & {"document_type", "processed", "info"}:
            return {"status": "warning", "msg": "Sorry, geen toegang!"}
        if "document_type" in params and params["document_type"] not in app.config["DOCUMENT_TYPE_LABELS"]:
            return {"status": "error", "msg": "Ongeldige attestsoort"}

        document = dl.document.Document.query.filter_by(id=document_id, active=True).with_for_update().first()
        if document is None:
            return {"status": "error", "msg": "Attest niet gevonden"}
        if not staff and document.username != current_user.username:
            return {"status": "warning", "msg": "Sorry, geen toegang!"}
        if "from_day" in params:
            params["from_day"] = datetime.date.fromisoformat(params["from_day"])
        if "nbr_days" in params:
            params["nbr_days"] = int(params["nbr_days"])
        if params.keys() & {"nbr_days", "day_part"}:
            params["day_part"] = normalize_day_part(params.get("nbr_days", document.nbr_days), params.get("day_part", document.day_part))

        regenerate = bool(pdf_fields & params.keys())
        if regenerate:
            old_path = Path("documents") / document.name
            images = __pdf_images(old_path)
            if not images and params.get("document_type", document.document_type) != document.document_type:
                return {"status": "warning", "msg": "Alleen bij een gescand attest kan de attestsoort worden gewijzigd."}

        document = dl.models.update(dl.document.Document, document, params, commit=False, timestamp=True)
        if document is None:
            return {"status": "error", "msg": "Attest niet opgeslagen"}
        if not regenerate:
            db.session.commit()
            return {"status": "ok", "msg": "Attest behandeld"}

        student = dl.models.get(dl.student.Student, ("username", "=", document.username))
        if not student:
            raise ValueError(f"Student {document.username} niet gevonden")
        filename = __document_filename(student, document.document_type, document.from_day)
        # Publish a complete PDF under a free name before moving the database record.
        with tempfile.TemporaryDirectory(dir=old_path.parent) as tmpdir:
            rendered_path = Path(tmpdir) / "attest.pdf"
            if images:
                __render_scan(document, student, images, rendered_path)
            else:
                __pdf_from_form(document, student, rendered_path)
            while True:
                candidate = old_path.parent / __make_unique_document_name(filename)
                try:
                    candidate.touch(exist_ok=False)
                except FileExistsError:
                    continue
                new_path = candidate
                break
            rendered_path.replace(new_path)
        document.name = new_path.name
        result = document.to_dict()
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        if new_path is not None:
            try:
                new_path.unlink(missing_ok=True)
            except OSError:
                log.exception("Could not remove unpublished PDF %s", new_path)
        log.error(f'{inspect.currentframe().f_code.co_name}: {e}')
        return {"status": "error", "msg": str(e)}
    try:
        old_path.unlink(missing_ok=True)
    except OSError:
        log.exception("Could not remove replaced PDF %s", old_path)
    return {"status": "ok", "msg": "Attest opgeslagen", "document": result}

def get(request):
    documents = []
    try:
        documents = al.models.get(dl.document.Document, request.args)
        for document in documents:
            with open(f"documents/{document['name']}", "rb") as file:
                document["file"] = base64.b64encode(file.read()).decode('utf-8')
        return documents
    except Exception as e:
        log.error(f'{inspect.currentframe().f_code.co_name}: {documents}, {e}')
        return {"status": "error", "msg": {str(e)}}

# Don't delete but set active to False
def delete(ids):
    try:
        documents = dl.models.get_m(dl.document.Document, ("id", "in", ids))
        for document in documents:
            document.active = False
        dl.models.commit()
        return {"status": "ok", "msg": "Documenten zijn verwijderd", "deleted_ids": [document.id for document in documents]}
    except Exception as e:
        log.error(f'{inspect.currentframe().f_code.co_name}: {e}')
        return {"status": "error", "msg": str(e)}

def export(ids):
    documents = dl.models.get_m(dl.document.Document, ("id", "in", ids))
    document_path = os.path.join(f"{app.root_path}", "..", "documents")
    files = [open(os.path.join(document_path, d.name), "rb") for d in documents if os.path.exists(os.path.join(document_path, d.name))]
    merger = PdfWriter()
    try:
        if len(documents) == 1:
            return send_from_directory(document_path, documents[0].name, as_attachment=True)
        pdf_bytes_list = [f.read() for f in files]
        for b in pdf_bytes_list:
            merger.append(io.BytesIO(b))  # append accepts file-like objects
        out = io.BytesIO()
        merger.write(out)
        out.seek(0)
        now = str(datetime.datetime.now())[0:19].replace(":", "-")
        return send_file(out, as_attachment=True, download_name=f"document-{now}.pdf", mimetype="application/pdf")
    except Exception as e:
        log.error(f'{inspect.currentframe().f_code.co_name}: {e}')
        return {"Er ging iets fout, waarschuw ICT"}
    finally:
        merger.close()
        [f.close() for f in files]
