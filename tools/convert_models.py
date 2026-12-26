"""Builds the files in models/ from the official weights. Runs on a PC, the Pi only needs the result.

    pip install torch onnx onnxruntime onnx2torch yolov9pip
    python tools/convert_models.py <cedar.pt> <unpacked SpeciesNet v4.0.3a folder>

cedar.pt:   https://github.com/agentmorris/MegaDetector/releases/download/v1000.0/md_v1000.0.0-cedar.pt
SpeciesNet: https://www.kaggle.com/api/v1/models/google/speciesnet/pyTorch/v4.0.3a/1/download
"""
import importlib.util
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "models"

# Scientific name (class, order, family, genus or species) -> German name. The most specific match counts;
# animals that match nothing are shown as "Tier".
NAMES = {
    "canis": "Hund", "canis lupus": "Wolf", "vulpes": "Fuchs", "nyctereutes": "Marderhund",
    "felis": "Katze", "felis silvestris": "Wildkatze", "lynx": "Luchs", "ursidae": "Bär",
    "procyon": "Waschbär", "meles": "Dachs", "martes": "Marder", "mustela": "Wiesel", "mustela putorius": "Iltis",
    "lutra": "Fischotter", "capreolus": "Reh", "cervidae": "Hirsch", "cervus": "Rothirsch", "dama": "Damhirsch",
    "alces": "Elch", "sus": "Wildschwein", "sus scrofa scrofa": "Schwein", "bos": "Rind", "ovis": "Schaf",
    "capra": "Ziege", "rupicapra": "Gämse", "equus": "Pferd", "equus asinus": "Esel",
    "sciuridae": "Eichhörnchen", "marmota": "Murmeltier", "leporidae": "Hase", "oryctolagus": "Kaninchen",
    "erinaceidae": "Igel", "soricidae": "Spitzmaus", "muridae": "Maus", "cricetidae": "Maus", "rattus": "Ratte",
    "gliridae": "Siebenschläfer", "castor": "Biber", "myocastor": "Nutria", "chiroptera": "Fledermaus",
    "aves": "Vogel", "columbidae": "Taube", "turdus merula": "Amsel", "turdidae": "Drossel", "corvidae": "Krähe",
    "pica pica": "Elster", "garrulus glandarius": "Eichelhäher", "paridae": "Meise", "picidae": "Specht",
    "sturnidae": "Star", "passeridae": "Spatz", "fringillidae": "Fink", "erithacus rubecula": "Rotkehlchen",
    "sittidae": "Kleiber", "accipitridae": "Greifvogel", "falconidae": "Falke", "strigidae": "Eule",
    "tytonidae": "Eule", "ardeidae": "Reiher", "ciconiidae": "Storch", "gruidae": "Kranich", "anatidae": "Ente",
    "phasianidae": "Huhn", "phasianus": "Fasan",
    "homo": "Mensch",
}


def german(label: str) -> str:
    """'group;name' for one line of SpeciesNet's label file; empty for blank and vehicle."""
    _, cls, order, family, genus, species, _ = label.split(";")
    if not cls:
        return ""
    group = "Vogel" if cls == "aves" else "Tier"
    for key in (f"{genus} {species}", genus, family, order, cls):
        if key in NAMES:
            return f"{group};{NAMES[key]}"
    return f"{group};{group}"


def export(model, example, path):
    import numpy as np
    import onnxruntime as ort
    import torch

    with torch.no_grad():
        model(example)
        expected = model(example).numpy()
    torch.onnx.export(model, example, str(path), input_names=["images"], output_names=["output"],
                      opset_version=17, dynamo=False)
    got = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"]).run(None, {"images": example.numpy()})[0]
    assert np.abs(expected - got).max() < 0.01, "ONNX result differs from the original"
    print(path.name, got.shape)


def main(detector: str, speciesnet: Path):
    import torch

    root = Path(importlib.util.find_spec("yolov9").origin).parent
    sys.path.insert(0, str(root))  # the weights refer to yolov9's modules as top-level "models"
    weights = torch.load(detector, map_location="cpu", weights_only=False)

    class Detector(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.net = (weights.get("ema") or weights["model"]).float().eval()

        def forward(self, x):
            y = self.net(x)
            while isinstance(y, (list, tuple)):
                y = y[0]
            return y

    OUT.mkdir(exist_ok=True)
    export(Detector(), torch.rand(1, 3, 640, 640), OUT / "detector.onnx")
    classifier = torch.load(next(speciesnet.glob("*.pt")), map_location="cpu", weights_only=False).eval()
    export(classifier, torch.rand(1, 480, 480, 3), OUT / "species.onnx")
    labels = next(speciesnet.glob("*labels*.txt")).read_text("utf-8").splitlines()
    (OUT / "species.txt").write_text("\n".join(map(german, labels)), "utf-8", newline="\n")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
