"""Lee el XML de un comprobante electrónico de SUNAT (UBL 2.1): el que nos da un proveedor o uno nuestro hecho por fuera."""
import re
from xml.etree import ElementTree as ET

from cobranza_db import centimos
from cuentas_db import DatoInvalido, texto

_NS = {"b": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
       "a": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
_TIPOS = {"01": "factura", "03": "boleta"}
_DOC = {"1": "DNI", "4": "CE", "6": "RUC", "7": "PASAPORTE"}


def leer(crudo):
    # Un comprobante de SUNAT nunca declara entidades: quien las trae quiere otra cosa
    if b"\x00" in crudo[:4000] or b"<!DOCTYPE" in crudo or b"<!ENTITY" in crudo:
        raise DatoInvalido("archivo", "El XML no es un comprobante de SUNAT.")
    try:
        raiz = ET.fromstring(crudo)
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise DatoInvalido("archivo", "No se pudo leer el XML. Descárgalo otra vez.") from exc

    def t(nodo, ruta):
        hallado = nodo.find(ruta, _NS) if nodo is not None else None
        return (hallado.text or "").strip() if hallado is not None else ""

    clase = raiz.tag.rsplit("}", 1)[-1]
    tipo = "nota_credito" if clase == "CreditNote" else _TIPOS.get(t(raiz, "b:InvoiceTypeCode")) if clase == "Invoice" else None
    numero = re.fullmatch(r"([A-Z0-9]{4})-0*(\d{1,8})", t(raiz, "b:ID").upper())
    if not tipo or not numero:
        raise DatoInvalido("archivo", "Solo se leen facturas, boletas y notas de crédito electrónicas.")

    def parte(etiqueta):
        p = raiz.find(f"a:{etiqueta}/a:Party", _NS)
        nodo = p.find("a:PartyIdentification/b:ID", _NS) if p is not None else None
        doc = t(p, "a:PartyIdentification/b:ID") or t(p, "a:PartyTaxScheme/b:CompanyID")
        codigo = nodo.get("schemeID", "") if nodo is not None else ""
        return {"doc": texto(doc, 15), "tipo_doc": _DOC.get(codigo, "RUC" if len(doc) == 11 else "DNI"),
                "nombre": texto(t(p, "a:PartyLegalEntity/b:RegistrationName") or t(p, "a:PartyName/b:Name"), 200)}

    igv = sum(centimos(t(s, "b:TaxAmount") or 0) for s in raiz.findall("a:TaxTotal/a:TaxSubtotal", _NS)
              if t(s, "a:TaxCategory/a:TaxScheme/b:ID") == "1000")
    vence = t(raiz, "b:DueDate") or max((t(p, "b:PaymentDueDate") for p in raiz.findall("a:PaymentTerms", _NS)), default="")
    credito = any(t(p, "b:PaymentMeansID").lower() == "credito" for p in raiz.findall("a:PaymentTerms", _NS))
    linea = "CreditNoteLine" if tipo == "nota_credito" else "InvoiceLine"
    firma = next((n.text for n in raiz.iter("{http://www.w3.org/2000/09/xmldsig#}DigestValue") if n.text), None)
    return {
        "tipo": tipo, "serie": numero[1], "correlativo": int(numero[2]), "numero": f"{numero[1]}-{numero[2]}", "fecha": t(raiz, "b:IssueDate"),
        "vence_at": vence or None, "credito": credito, "moneda": t(raiz, "b:DocumentCurrencyCode") or "PEN",
        "total": centimos(t(raiz, "a:LegalMonetaryTotal/b:PayableAmount") or 0), "igv": igv,
        "detalle": texto("; ".join(filter(None, (t(x, "a:Item/b:Description") for x in raiz.findall(f"a:{linea}", _NS)))), 250),
        "emisor": parte("AccountingSupplierParty"), "cliente": parte("AccountingCustomerParty"), "hash": firma,
        "modifica": t(raiz, "a:BillingReference/a:InvoiceDocumentReference/b:ID").upper() or None,
        "motivo_codigo": t(raiz, "a:DiscrepancyResponse/b:ResponseCode") or None, "motivo": texto(t(raiz, "a:DiscrepancyResponse/b:Description"), 200) or None,
    }
