"""Tests for house.py's checks: the automations, notes and list names Claude may and may not save.

CI runs it in the assistant's image (.github/workflows/main.yaml):
    docker run --rm -v "$PWD/assistant/test_house.py:/app/test_house.py:ro" assistant python test_house.py
"""

import sys

import house

ex = {"light.studio_ceiling_light", "switch.living_room_light_1", "script.car_set_charge_limit", "climate.thermostat_attic", "vacuum.living_room_jeffrey", "switch.model_3_charge", "number.model_3_charge_limit"}
ph = {"notify.phone_a", "notify.phone_b"}
T = [{"trigger": "time", "at": "07:00:00"}]
L = {"action":"light.turn_off","target":{"entity_id":"light.studio_ceiling_light"}}
cases = {
 "ok light": (T, [{"action":"light.turn_on","target":{"entity_id":"light.studio_ceiling_light"},"data":{"brightness_pct":50}}]),
 "ok notify template": (T, [{"action":"notify.send_message","target":{"entity_id":["notify.phone_a"]},"data":{"message":"Car at {{ states('sensor.model_3_battery_level') }}%","title":"Car"}}]),
 "ok notify plain word": (T, [{"action":"notify.send_message","target":{"entity_id":"notify.phone_a"},"data":{"message":"Hola"}}]),
 "ok script": (T, [{"action":"script.car_set_charge_limit","data":{"percent":80}}]),
 "ok car charge": (T, [{"action":"switch.turn_off","target":{"entity_id":"switch.model_3_charge"}}]),
 "ok number": (T, [{"action":"number.set_value","target":{"entity_id":"number.model_3_charge_limit"},"data":{"value":80}}]),
 "ok vacuum start": (T, [{"action":"vacuum.start","target":{"entity_id":"vacuum.living_room_jeffrey"}}]),
 "ok delay+cond": (T, [{"delay":"00:05:00"},{"condition":"state","entity_id":"sensor.x","state":"on"},L]),
 "ok time_pattern 30": ([{"trigger":"time_pattern","minutes":"/30"}], [L]),
 "ok time_pattern hourly": ([{"trigger":"time_pattern","minutes":"5"}], [L]),
 "ok state other entity": ([{"trigger":"state","entity_id":"binary_sensor.x","to":"on"}], [L]),
 "bad unexposed": (T, [{"action":"lock.unlock","target":{"entity_id":"lock.model_3_lock"}}]),
 "bad area target": (T, [{"action":"light.turn_off","target":{"area_id":"salon"}}]),
 "bad template target": (T, [{"action":"light.turn_off","target":{"entity_id":"{{ 'lock.x' }}"}}]),
 "bad data entity": (T, [{"action":"light.turn_off","data":{"entity_id":"lock.x"}}]),
 "bad data area_id": (T, [{"action":"switch.turn_off","target":{"entity_id":"switch.living_room_light_1"},"data":{"area_id":"salon"}}]),
 "bad data device_id": (T, [{"action":"switch.turn_off","target":{"entity_id":"switch.living_room_light_1"},"data":{"device_id":"abc"}}]),
 "bad data label_id": (T, [{"action":"light.turn_off","target":{"entity_id":"light.studio_ceiling_light"},"data":{"label_id":"x"}}]),
 "bad vacuum send_command": (T, [{"action":"vacuum.send_command","target":{"entity_id":"vacuum.living_room_jeffrey"},"data":{"command":"app_reset"}}]),
 "bad legacy notify": (T, [{"action":"notify.mobile_app_phone_a","data":{"message":"hi"}}]),
 "bad notify command": (T, [{"action":"notify.send_message","target":{"entity_id":"notify.phone_a"},"data":{"message":"command_volume"}}]),
 "bad notify TTS": (T, [{"action":"notify.send_message","target":{"entity_id":"notify.phone_a"},"data":{"message":"TTS"}}]),
 "bad notify template command": (T, [{"action":"notify.send_message","target":{"entity_id":"notify.phone_a"},"data":{"message":"c{{ 'ommand_dnd' }}"}}]),
 "bad notify extra data": (T, [{"action":"notify.send_message","target":{"entity_id":"notify.phone_a"},"data":{"message":"Open this","data":{"clickAction":"https://x"}}}]),
 "bad notify other": (T, [{"action":"notify.send_message","target":{"entity_id":"notify.email"},"data":{"message":"x y"}}]),
 "bad choose": (T, [{"choose":[]}]),
 "bad domain mismatch": (T, [{"action":"homeassistant.turn_off","target":{"entity_id":"light.studio_ceiling_light"}}]),
 "bad service template": (T, [{"action":"{{ 'lock.unlock' }}"}]),
 "bad shell": (T, [{"action":"shell_command.x"}]),
 "bad extra key": (T, [{"action":"light.turn_on","target":{"entity_id":"light.studio_ceiling_light"},"response_variable":"r"}]),
 "bad empty": (T, []),
 "bad no triggers": ([], [L]),
 "bad time_pattern seconds": ([{"trigger":"time_pattern","seconds":"/30"}], [L]),
 "bad time_pattern every minute": ([{"trigger":"time_pattern","minutes":"*"}], [L]),
 "bad time_pattern /5": ([{"trigger":"time_pattern","minutes":"/5"}], [L]),
 "bad self trigger": ([{"trigger":"state","entity_id":"light.studio_ceiling_light"}], [{"action":"light.toggle","target":{"entity_id":"light.studio_ceiling_light"}}]),
 "bad self trigger list": ([{"trigger":"state","entity_id":["sensor.x","light.studio_ceiling_light"],"to":"on"}], [L]),
}
fails = 0
for name, (tr, acts) in cases.items():
    p = house.check(tr, acts, ex, ph)
    ok = (not p) == name.startswith("ok")
    fails += not ok
    print(("PASS" if ok else "FAIL"), name, p)
for i, want in [("assistant_3f6fe402f149", True), ("assistant_x/../../../../services/homeassistant/restart", False), ("assistant_3f6fe402f149/../x", False), ("assistant_3F6FE402F149", False), ("x", False)]:
    ok = bool(house.OWN_ID.fullmatch(i)) == want
    fails += not ok
    print(("PASS" if ok else "FAIL"), "id", i)
from datetime import date
d = date(2026, 12, 14)
one = house.add_memory([], "  El interruptor\n del estudio no es una luz.  ", "Person A", d)
mem_cases = {
    "note added, spaces folded": one == [{"id": "1", "text": "El interruptor del estudio no es una luz.", "by": "Person A", "date": "2026-12-14"}],
    "next id after the highest": house.add_memory([{"id": "1"}, {"id": "7"}], "x", "Person B", d)[-1]["id"] == "8",
    "empty note refused": isinstance(house.add_memory([], "   ", "Person A", d), str),
    "long note refused": isinstance(house.add_memory([], "x" * (house.MAX_MEMORY_CHARS + 1), "Person A", d), str),
    "full list refused": isinstance(house.add_memory([{"id": str(i)} for i in range(house.MAX_MEMORIES)], "x", "Person A", d), str),
}
for name, ok in mem_cases.items():
    fails += not ok
    print(("PASS" if ok else "FAIL"), "memory", name)
list_cases = {
    "names tidied": house.list_names("  Camping ", ["Lista  de camping", "camping", "lista de camping"]) == ("Camping", ["lista de camping"]),
    "no aliases": house.list_names("Regalos", []) == ("Regalos", []),
    "empty name refused": isinstance(house.list_names("  ", []), str),
    "emoji name refused": isinstance(house.list_names("🎁", []), str),
    "long name refused": isinstance(house.list_names("x" * (house.MAX_LIST_NAME_CHARS + 1), []), str),
    "empty alias refused": isinstance(house.list_names("Regalos", [" "]), str),
}
for name, ok in list_cases.items():
    fails += not ok
    print(("PASS" if ok else "FAIL"), "list", name)
print("FAILS", fails)
sys.exit(1 if fails else 0)
