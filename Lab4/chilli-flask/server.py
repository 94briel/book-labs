from flask import Flask, request, jsonify

app = Flask(__name__)

chillies = []
next_id = 1


@app.route("/chillies", methods=["GET"], strict_slashes=False)
def get_chillies():
    return jsonify(chillies)


@app.route("/chillies/<int:chilli_id>", methods=["GET"])
def get_chilli(chilli_id):
    chilli = next((c for c in chillies if c["id"] == chilli_id), None)
    if chilli is None:
        return jsonify({"error": f"No chilli with id {chilli_id} is available"}), 404
    return jsonify(chilli)


@app.route("/chillies", methods=["POST"], strict_slashes=False)
def create_chilli():
    global next_id
    data = request.get_json(silent=True) or {}
    if not data.get("chName") or not data.get("chOrigin") or data.get("chHeat") in (None, ""):
        return jsonify({"error": "chName, chOrigin and chHeat are required"}), 400
    try:
        heat = int(data["chHeat"])
    except (TypeError, ValueError):
        return jsonify({"error": "chHeat must be a number"}), 400
    chilli = {"id": next_id, "chName": data["chName"], "chOrigin": data["chOrigin"], "chHeat": heat}
    next_id += 1
    chillies.append(chilli)
    return jsonify(chilli), 201, {"Location": f"/chillies/{chilli['id']}"}


@app.route("/chillies/<int:chilli_id>", methods=["PUT"])
def update_chilli(chilli_id):
    chilli = next((c for c in chillies if c["id"] == chilli_id), None)
    if chilli is None:
        return jsonify({"error": f"No chilli with id {chilli_id} is available"}), 404
    data = request.get_json(silent=True) or {}
    if not data.get("chName") or not data.get("chOrigin") or data.get("chHeat") in (None, ""):
        return jsonify({"error": "chName, chOrigin and chHeat are required"}), 400
    try:
        heat = int(data["chHeat"])
    except (TypeError, ValueError):
        return jsonify({"error": "chHeat must be a number"}), 400
    chilli.update(chName=data["chName"], chOrigin=data["chOrigin"], chHeat=heat)
    return jsonify(chilli)


@app.route("/chillies/<int:chilli_id>", methods=["DELETE"])
def delete_chilli(chilli_id):
    global chillies
    chillies = [c for c in chillies if c["id"] != chilli_id]
    return "", 204


@app.route("/healthz", methods=["GET"])
def health_check():
    return jsonify({"status": "ok"}), 200


@app.errorhandler(404)
def not_found(error):
    return jsonify({"error": "No resource lives at this address"}), 404


if __name__ == "__main__":
    app.run(port=3001, debug=True)
