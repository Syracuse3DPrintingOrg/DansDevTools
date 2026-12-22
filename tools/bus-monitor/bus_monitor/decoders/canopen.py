"""CANopen (CiA 301) on 11-bit CAN: what each COB-ID is, and the parts that report trouble.

The function code is the top four bits of the identifier and the node id the
low seven. EMCY messages carry an error code and the error register; both are
shown as faults (an error code of 0000 means the node has cleared its error).
SDO aborts are faults with the abort code's text.
"""

from __future__ import annotations

from .base import make_item

NMT_COMMANDS = {1: "Start", 2: "Stop", 0x80: "Enter pre-operational", 0x81: "Reset node", 0x82: "Reset communication"}
STATES = {0: "Boot-up", 4: "Stopped", 5: "Operational", 0x7F: "Pre-operational"}

ERROR_CODES = {
    0x0000: "Error reset or no error", 0x1000: "Generic error", 0x2000: "Current", 0x2100: "Current, device input side",
    0x2200: "Current inside the device", 0x2300: "Current, device output side", 0x3000: "Voltage",
    0x3100: "Mains voltage", 0x3200: "Voltage inside the device", 0x3300: "Output voltage", 0x4000: "Temperature",
    0x4100: "Ambient temperature", 0x4200: "Device temperature", 0x5000: "Device hardware", 0x6000: "Device software",
    0x6100: "Internal software", 0x6200: "User software", 0x6300: "Data set", 0x7000: "Additional modules",
    0x8000: "Monitoring", 0x8100: "Communication", 0x8110: "CAN overrun (objects lost)",
    0x8120: "CAN in error passive mode", 0x8130: "Life guard or heartbeat error", 0x8140: "Recovered from bus off",
    0x8150: "CAN-ID collision", 0x8200: "Protocol error", 0x8210: "PDO not processed due to length error",
    0x8220: "PDO length exceeded", 0x8230: "DAM MPDO not processed, destination object not available",
    0x8240: "Unexpected SYNC data length", 0x8250: "RPDO timeout", 0x9000: "External error",
    0xF000: "Additional functions", 0xFF00: "Device specific",
}
ERROR_REGISTER = {0: "generic", 1: "current", 2: "voltage", 3: "temperature", 4: "communication",
                  5: "device profile specific", 6: "reserved", 7: "manufacturer specific"}

SDO_ABORTS = {
    0x05030000: "Toggle bit not alternated", 0x05040000: "SDO protocol timed out",
    0x05040001: "Command specifier not valid or unknown", 0x05040005: "Out of memory",
    0x06010000: "Unsupported access to an object", 0x06010001: "Attempt to read a write only object",
    0x06010002: "Attempt to write a read only object", 0x06020000: "Object does not exist in the object dictionary",
    0x06040041: "Object cannot be mapped to the PDO", 0x06040042: "PDO length exceeded",
    0x06040043: "General parameter incompatibility", 0x06040047: "General internal incompatibility in the device",
    0x06060000: "Access failed due to a hardware error", 0x06070010: "Data type does not match, length of service parameter does not match",
    0x06090011: "Sub-index does not exist", 0x06090030: "Value range of parameter exceeded",
    0x06090031: "Value of parameter written too high", 0x06090032: "Value of parameter written too low",
    0x08000000: "General error", 0x08000020: "Data cannot be transferred or stored to the application",
    0x08000021: "Data cannot be transferred or stored because of local control",
    0x08000022: "Data cannot be transferred or stored because of the present device state",
    0x08000024: "No data available",
}


def error_code_text(code: int) -> str:
    for key in (code, code & 0xFFF0, code & 0xFF00, code & 0xF000):
        if key in ERROR_CODES:
            return ERROR_CODES[key]
    return f"error code {code:04X}"


def function_of(cob_id: int) -> tuple[str, int]:
    fc, node = cob_id >> 7, cob_id & 0x7F
    if cob_id == 0:
        return "NMT", 0
    if cob_id == 0x80:
        return "SYNC", 0
    if cob_id == 0x100:
        return "TIME", 0
    if cob_id in (0x7E4, 0x7E5):
        return "LSS", 0
    names = {1: "EMCY", 3: "TPDO1", 4: "RPDO1", 5: "TPDO2", 6: "RPDO2", 7: "TPDO3", 8: "RPDO3", 9: "TPDO4",
             10: "RPDO4", 11: "SDO reply", 12: "SDO request", 14: "Heartbeat"}
    return names.get(fc, f"function {fc}"), node


def decode_sdo(data: bytes, request: bool) -> tuple[str, dict, list[str]]:
    if len(data) < 4:
        return "short SDO", {}, ["SDO shorter than 4 bytes"]
    cs = data[0] >> 5
    index = data[1] | data[2] << 8
    sub = data[3]
    fields = {"index": f"{index:04X}", "subindex": sub}
    where = f"{index:04X}sub{sub}"
    if cs == 4:
        code = int.from_bytes(data[4:8], "little") if len(data) >= 8 else 0
        text = SDO_ABORTS.get(code, f"abort code {code:08X}")
        fields.update({"abort": f"{code:08X}", "abort_text": text})
        return f"SDO abort {where}: {text}", fields, [f"SDO abort on {where}: {text}"]
    expedited, sized = data[0] >> 1 & 1, data[0] & 1
    if request:
        if cs == 1:
            if expedited:
                n = 4 - (data[0] >> 2 & 3) if sized else 4
                fields["value"] = int.from_bytes(data[4:4 + n], "little")
                return f"SDO write {where} = {fields['value']}", fields, []
            return f"SDO write {where} (segmented)", fields, []
        if cs == 2:
            return f"SDO read {where}", fields, []
        return f"SDO request, command {cs}", fields, []
    if cs == 2:
        if expedited:
            n = 4 - (data[0] >> 2 & 3) if sized else 4
            fields["value"] = int.from_bytes(data[4:4 + n], "little")
            return f"SDO read reply {where} = {fields['value']}", fields, []
        return f"SDO read reply {where} (segmented, {int.from_bytes(data[4:8], 'little')} bytes)", fields, []
    if cs == 3:
        return f"SDO write confirmed {where}", fields, []
    return f"SDO reply, command {cs}", fields, []


class CanopenDecoder:
    name = "canopen"

    def feed_can(self, msg: dict) -> list[dict]:
        data = bytes(msg["data"])
        cob = msg["id"]
        if msg.get("ext"):
            return [make_item(f"{cob:08X} 29-bit frame, not CANopen", data, {"id": f"{cob:08X}"}, [],
                              decoder=self.name)]
        func, node = function_of(cob)
        fields: dict = {"cob_id": f"{cob:03X}", "function": func, "node": node}
        faults: list[str] = []
        summary = f"{cob:03X} {func}" + (f" node {node}" if node else "")
        if func == "NMT" and len(data) >= 2:
            cmd = NMT_COMMANDS.get(data[0], f"command {data[0]:02X}")
            fields.update({"command": cmd, "target": data[1]})
            summary = f"NMT {cmd} {'all nodes' if data[1] == 0 else f'node {data[1]}'}"
        elif func == "EMCY":
            code = data[0] | data[1] << 8 if len(data) >= 2 else 0
            reg = data[2] if len(data) >= 3 else 0
            bits = [ERROR_REGISTER[b] for b in range(8) if reg >> b & 1]
            fields.update({"error_code": f"{code:04X}", "error_text": error_code_text(code),
                           "error_register": f"{reg:02X}", "register_bits": bits,
                           "manufacturer": data[3:8].hex(" ")})
            if code != 0:
                faults.append(f"Node {node} EMCY {code:04X}: {error_code_text(code)}"
                              + (f" (error register: {', '.join(bits)})" if bits else ""))
            summary = f"EMCY node {node}: {error_code_text(code)}"
        elif func == "Heartbeat" and data:
            state = STATES.get(data[0] & 0x7F, f"state {data[0]:02X}")
            fields["state"] = state
            summary = f"Heartbeat node {node}: {state}"
        elif func in ("SDO request", "SDO reply"):
            text, more, faults = decode_sdo(data, func == "SDO request")
            fields.update(more)
            summary = f"node {node} {text}"
        elif func.startswith(("TPDO", "RPDO")):
            fields["data"] = data.hex(" ")
            summary = f"{func} node {node}: {data.hex(' ')}"
        return [make_item(summary, data, fields, faults, ok=True, decoder=self.name)]
