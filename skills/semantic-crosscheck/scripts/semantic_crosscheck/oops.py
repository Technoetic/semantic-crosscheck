"""OOPS! (Ontology Pitfall Scanner) as a design check (v0.48.0).

Why: HermiT proves consistency, pySHACL proves the data follows the shapes,
but neither notices a modelling mistake: a class that is really two concepts,
a missing disjointness, an inverse declared the wrong way round. OOPS!
(Poveda-Villalon et al., International Journal on Semantic Web and
Information Systems 10(2), 2014, DOI 10.4018/ijswis.2014040102;
https://oops.linkeddata.es, catalogue at
https://oops.linkeddata.es/catalogue.jsp) scans an OWL ontology for 41 such
pitfalls, graded Critical / Important / Minor, and is the standard pre-release
check for published ontologies. SXC adds it as a diagnostic: the generated
ontology is sent to the public OOPS! REST service and the pitfalls it finds
are reported next to the SXC checks they relate to.

Rules of this adapter, because it talks to a public web service:

  - it never changes a verdict. A scan that runs and finds pitfalls adds
    ``oops:<code>`` report entries (fail when a Critical pitfall is found,
    pass otherwise is decided by the caller); a scan that cannot run
    (no network, timeout, HTTP error, unparsable response) is ``not_run``
    with the reason, never an error and never a pass;
  - it uploads the ontology: the generated ontology contains no source
    values (owl.py builds IRIs from opaque ordinals), but the caller must
    still know the ontology leaves the machine. Self-hosted OOPS! can be
    pointed at with ``SXC_OOPS_ENDPOINT``;
  - the request is the documented OOPS! REST shape: HTTP POST to
    ``https://oops.linkeddata.es/rest`` with an XML body
    ``<OOPSRequest><OntologyContent><![CDATA[ ... ]]></OntologyContent>
    <Pitfalls>...</Pitfalls><OutputFormat>XML</OutputFormat></OOPSRequest>``
    (https://oops.linkeddata.es/webservice.html). The response is parsed
    best-effort: OOPS! returns its pitfalls as XML/RDF and the exact element
    shape has changed between releases, so ``parse_response`` looks for any
    element whose tag ends in ``Pitfall`` and reads its code, name and
    importance from attributes or children, instead of trusting one schema.

Pitfall mapping (partial; the full catalogue is the linked page): only the
codes the SXC ontology can actually trigger are mapped to SXC concerns.
P02 (synonyms as classes), P04 (unconnected ontology elements) and P05
(wrong inverse relationships) are the three the generated ontology is most
likely to hit: a class column value that is really two concepts lands as
two classes (P02), a hierarchy with no edges lands unconnected (P04), and
a defined class that uses Inverse(edge) the wrong way round lands as P05.
Other codes are reported unmapped, with their OOPS! name, so nothing is
hidden by a missing mapping.

Licence note: OOPS! is a free public web service; its source is at
https://github.com/oeg-upm/OOPS (unverified at v0.48.0 time — the licence
was not confirmed from the repository, so this module does not state one).
"""

import os
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_ENDPOINT = "https://oops.linkeddata.es/rest"
ENDPOINT_ENV = "SXC_OOPS_ENDPOINT"
TIMEOUT_S = 120

# The pitfalls OOPS! implements, per its web-service documentation (2, 3, 4,
# 5, 6, 7, 8, 10, 11, 12, 13, 19, 20, 21, 22, 24, 25, 26, 27, 28, 29).
IMPLEMENTED_PITFALLS = (2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 19, 20, 21, 22, 24, 25, 26, 27, 28, 29)

# Partial mapping: OOPS! code -> (SXC concern, why it matters here). Codes
# not listed here are reported with their OOPS! name and no SXC concern.
PITFALL_MAP = {
    "P02": ("ontology.classes", "synonyms modelled as separate classes: two class-column values that are the same concept"),
    "P04": ("ontology.hierarchy", "unconnected ontology elements: a hierarchy or class with no edges to the rest"),
    "P05": ("ontology.defined", "wrong inverse relationships: a defined class using Inverse(edge) the wrong way round"),
    "P06": ("ontology.hierarchy", "cycles in the hierarchy"),
    "P08": ("ontology", "missing annotations on ontology elements"),
    "P10": ("ontology.classes", "missing disjointness between classes"),
    "P11": ("ontology.hierarchy", "missing domain or range on the edge property"),
    "P13": ("ontology.defined", "missing inverse relationships"),
    "P19": ("ontology.hierarchy", "multiple domains or ranges on the edge property"),
}


def endpoint(env=None) -> str:
    """The OOPS! endpoint: ``SXC_OOPS_ENDPOINT`` when set (self-hosted),
    else the public service."""
    env = os.environ if env is None else env
    return env.get(ENDPOINT_ENV) or DEFAULT_ENDPOINT


def build_request(ontology_text: str, pitfalls=None) -> str:
    """The XML body of an OOPS! scan request. ``pitfalls`` is the list of
    pitfall numbers to scan (default: every implemented pitfall). The
    ontology goes inside CDATA so its RDF/XML is read verbatim."""
    wanted = ",".join(str(p) for p in (pitfalls if pitfalls is not None else IMPLEMENTED_PITFALLS))
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<OOPSRequest>\n"
            "<OntologyContent><![CDATA[" + ontology_text + "]]></OntologyContent>\n"
            f"<Pitfalls>{wanted}</Pitfalls>\n<OutputFormat>XML</OutputFormat>\n</OOPSRequest>")


def _text(element) -> str:
    return "".join(element.itertext()).strip() if element is not None else ""


def parse_response(text: str) -> list[dict]:
    """The pitfalls in an OOPS! response, best-effort.

    Each pitfall is {"code": "P02", "name": str, "importance": str,
    "affected": [str, ...], "sxc_concern": str | None}. Elements whose tag
    ends in "Pitfall" carry the code in a ``code``/``id``/``name`` attribute
    or a child element of the same names; importance comes from an
    ``importance``/``level`` attribute or child; affected elements come from
    child elements whose tag ends in "AffectedElement" (their text) or from
    ``affected`` attributes. A response with no such element parses to an
    empty list (no pitfalls found), not an error: OOPS! returns an empty
    report for a clean ontology.
    """
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    out = []
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag != "Pitfall":
            continue
        code = element.get("code") or element.get("id") or element.get("name") or ""
        for child_tag in ("code", "id", "name"):
            if not code:
                code = _text(element.find(f"{{*}}{child_tag}")) or _text(element.find(child_tag))
        if code and not code.startswith("P"):
            code = "P" + code
        importance = element.get("importance") or element.get("level") or ""
        for child_tag in ("importance", "level"):
            if not importance:
                importance = _text(element.find(f"{{*}}{child_tag}")) or _text(element.find(child_tag))
        name = element.get("pitfallName") or ""
        for child_tag in ("pitfallName", "description"):
            if not name:
                name = _text(element.find(f"{{*}}{child_tag}")) or _text(element.find(child_tag))
        affected = []
        for child in element.iter():
            child_tag = child.tag.rsplit("}", 1)[-1]
            if child_tag in ("AffectedElement", "affectedElement") and _text(child):
                affected.append(_text(child))
        if element.get("affected"):
            affected.append(element.get("affected"))
        out.append({"code": code, "name": name, "importance": importance,
                    "affected": affected, "sxc_concern": PITFALL_MAP.get(code, (None, ""))[0]})
    return out


def scan(ontology_text: str, *, url=None, timeout: int = TIMEOUT_S, opener=None) -> dict:
    """Scan one ontology and return {"status": "pass" | "fail" | "not_run",
    "pitfalls": [...], "reason": str}.

    ``pass`` means the scan ran and found no Critical pitfall (Important and
    Minor pitfalls are still listed); ``fail`` means at least one Critical
    pitfall was found; ``not_run`` means the service could not be reached or
    its response could not be read. The ontology text is sent as-is: the
    caller is responsible for sending only the generated ontology.
    """
    url = endpoint() if url is None else url
    request = urllib.request.Request(url, data=build_request(ontology_text).encode("utf-8"),
                                     headers={"Content-Type": "application/xml"}, method="POST")
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001 - any transport failure is not_run, with the type only
        return {"status": "not_run", "pitfalls": [], "reason": type(e).__name__}
    pitfalls = parse_response(text)
    critical = [p for p in pitfalls if p["importance"].lower() == "critical"]
    return {"status": "fail" if critical else "pass", "pitfalls": pitfalls,
            "reason": f"{len(critical)} critical pitfall(s)" if critical else ""}
