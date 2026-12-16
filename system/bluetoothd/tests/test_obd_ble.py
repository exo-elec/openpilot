"""OBD2 over BLE helpers: characteristic choice, read-only whitelist, ELM327 reply parsing."""
import pytest

from openpilot.system.bluetoothd import obd_ble as O

FFF0 = '0000fff0-0000-1000-8000-00805f9b34fb'
FFE0 = '0000ffe0-0000-1000-8000-00805f9b34fb'


def test_separate_notify_and_write_characteristics_are_picked_by_property_not_order():
  svc = {FFF0: [('fff2', {'write', 'write-without-response'}), ('fff1', {'notify'})]}
  c = O.pick_uart_characteristics(svc)
  assert (c.notify, c.write, c.write_without_response) == ('fff1', 'fff2', False)


def test_one_shared_characteristic_serves_both():
  c = O.pick_uart_characteristics({FFE0.upper(): [('ffe1', {'read', 'write-without-response', 'notify'})]})
  assert c.notify == c.write == 'ffe1' and c.write_without_response


def test_unknown_or_incomplete_service_is_none():
  assert O.pick_uart_characteristics({'0000180f-0000-1000-8000-00805f9b34fb': [('2a19', {'read', 'notify'})]}) is None
  assert O.pick_uart_characteristics({FFF0: [('fff1', {'notify'})]}) is None


@pytest.mark.parametrize('cmd', ['ATZ', 'atz', 'AT E0', '010D', '01 0c', 'ATSP0'])
def test_allowed_commands(cmd):
  assert O.is_allowed_command(cmd)


@pytest.mark.parametrize('cmd', ['04', '0400', '2F0301', '22F190', '3E00', 'ATSH7E0', 'ATPP', '0300', '', '01', '010G', '010D\r0400'])
def test_anything_that_could_change_the_car_or_the_adapter_is_refused(cmd):
  assert not O.is_allowed_command(cmd)
  with pytest.raises(ValueError):
    O.build_command(cmd)


def test_build_command_is_upper_ascii_with_carriage_return():
  assert O.build_command('01 0d') == b'010D\r'


def test_reply_is_assembled_across_mtu_sized_chunks_until_the_prompt():
  r = O.Reply()
  assert r.feed(b'010D\r41 0') is None
  assert r.feed(b'D 3C\r\r') is None
  assert r.feed(b'>') == '010D\r41 0D 3C\r\r'


@pytest.mark.parametrize('text,pid,data', [
  ('41 0D 3C\r', '010D', b'\x3c'),
  ('010D\r410D3C\r\r', '010D', b'\x3c'),               # echo on, spaces off
  ('SEARCHING...\r41 0C 1A F8\r', '010C', b'\x1a\xf8'),
  ('41 0d 3c', '010D', b'\x3c'),                       # lower case
])
def test_parse_reply_returns_data_bytes(text, pid, data):
  assert O.parse_reply(text, pid) == data


@pytest.mark.parametrize('text', ['NO DATA\r', 'UNABLE TO CONNECT\r', 'BUS INIT: ...ERROR\r', '?\r', '', '41 0C 1A F8\r'])
def test_errors_empty_and_replies_to_other_requests_are_none(text):
  assert O.parse_reply(text, '010D') is None


def test_decode_standard_pids():
  assert O.decode('010D', b'\x3c') == ('speed_kph', 60.0)
  assert O.decode('01 0d', b'\x3c') == ('speed_kph', 60.0)
  assert O.decode('010C', b'\x1a\xf8') == ('rpm', 1726.0)
  assert O.decode('0105', b'\x7b') == ('coolant_c', 83.0)
  assert O.decode('010C', b'\x1a') is None            # too short
  assert O.decode('01FF', b'\x00') is None            # not a known PID


def test_parse_reply_edge_cases_spaces_multiecu_and_errors():
  # Space-separated PID request & multi-ECU broadcast (take first ECU, don't concatenate)
  assert O.parse_reply('41 0D 3C\r41 0D 3C\r', '01 0D') == b'\x3c'
  # Non-mode-01 request rejected
  assert O.parse_reply('44 00\r', '0400') is None
  # Full ELM327 error list
  for err in ('BUFFER FULL\r', 'DATA ERROR\r', '<DATA ERROR\r', 'FB ERROR\r', 'LV RESET\r'):
    assert O.parse_reply(err, '010D') is None


def test_reply_caps_buffer_and_drains_coalesced_prompts():
  r = O.Reply(max_buf=64)
  assert r.feed(b'A' * 200) is None
  assert len(r._buf) <= 64
  r.reset()
  assert r.feed_all(b'OK\r>41 0D 3C\r>') == ['OK\r', '41 0D 3C\r']


def test_nordic_uart_and_microchip_issc_services_supported():
  nus = {'6E400001-B5A3-F393-E0A9-E50E24DCCA9E': [('6e400002', {'WRITE'}), ('6e400003', {'NOTIFY'})]}
  c = O.pick_uart_characteristics(nus)
  assert c is not None and (c.write, c.notify, c.write_without_response) == ('6e400002', '6e400003', False)
  issc = {'49535343-fe7d-4ae5-8fa9-9fafd205e455': [('tx', {'indicate'}), ('rx', {'write-without-response'})]}
  c2 = O.pick_uart_characteristics(issc)
  assert c2 is not None and (c2.write, c2.notify, c2.write_without_response) == ('rx', 'tx', True)


def test_obd_ble_manager_lifecycle_and_parked_guard():
  store: dict[str, str] = {}

  class _FakeParams:
    def get(self, k):
      return store.get(k)

    def put_nonblocking(self, k, v):
      store[k] = v

  now = [100.0]
  mgr = O.ObdBleManager(params=_FakeParams(), clock=lambda: now[0])
  assert mgr.status_payload()['state'] == 'not_installed'

  # Pairing refused while driving
  denied = mgr.handle_setup({'action': 'pair', 'address': 'aa:bb:cc:dd:ee:11'}, parked=False)
  assert denied['ok'] is False and denied['error'] == 'parked_only'
  assert mgr.paired_address == ''

  # Scan & pair while parked
  mgr.record_candidate('aa-bb-cc-dd-ee-11', name='Veepeak BLE', rssi=-52)
  scan = mgr.handle_setup({'action': 'scan', 'enable': True}, parked=True)
  assert scan['ok'] is True and scan['candidates'][0]['address'] == 'AA:BB:CC:DD:EE:11'
  paired = mgr.handle_setup({'action': 'pair', 'address': 'aa:bb:cc:dd:ee:11'}, parked=True)
  assert paired['ok'] is True and store['ObdBleDeviceAddr'] == 'AA:BB:CC:DD:EE:11'
  assert mgr.status_payload()['state'] == 'searching'

  # Read-only PID list rejects mode 04 / UDS
  with pytest.raises(ValueError):
    mgr.handle_setup({'action': 'set_pids', 'pids': ['010D', '0400']}, parked=True)
  upd = mgr.handle_setup({'action': 'set_pids', 'pids': ['01 0d', '010c']}, parked=False)
  assert upd['pids'] == ['010D', '010C']

  # Connect -> AT init sequence -> PID poll -> decoded metrics -> connected state
  uart = mgr.on_connected({FFF0: [('fff2', {'write'}), ('fff1', {'notify'})]})
  assert uart is not None and mgr.status_payload()['state'] == 'no_data'
  for expected in O.INIT_COMMANDS:
    assert mgr.next_command() == (expected + '\r').encode('ascii')
    assert mgr.next_command() is None  # waits for '>'
    assert mgr.on_notify(b'OK\r>') == []

  assert mgr.next_command() == b'010D\r'
  assert mgr.on_notify(b'41 0D 3C\r>') == [('speed_kph', 60.0)]
  st = mgr.status_payload()
  assert st['state'] == 'connected' and st['values']['speed_kph'] == 60.0

  # Forget while parked clears address and disconnects
  assert mgr.handle_setup({'action': 'forget'}, parked=False)['ok'] is False
  assert mgr.handle_setup({'action': 'forget'}, parked=True)['ok'] is True
  assert mgr.paired_address == '' and store['ObdBleDeviceAddr'] == ''
  assert mgr.status_payload()['state'] == 'not_installed'


def test_accessory_status_plain_neutral_wording():
  from openpilot.system.bluetoothd import accessory_status as A

  empty = A.build_accessory_status(now=10.0)
  assert empty['radar'] == {'state': 'not_installed', 'label': 'CornerPilot not installed', 'installed': 0, 'reporting': 0}
  assert empty['obd2'] == {'state': 'not_installed', 'label': 'OBD2 not installed', 'sampleAgeS': None}
  assert empty['phone'] == {'state': 'not_paired', 'label': 'NavPilot not paired'}

  full = A.build_accessory_status(
    radar_enabled=True,
    radar_installed_corners=2,
    radar_reporting_corners=2,
    obd_status={'installed': True, 'state': 'connected', 'sampleAgeS': 0.5},
    phone_paired=True,
    phone_connected=True,
    now=12.0,
  )
  assert full['radar']['state'] == 'connected' and '2/2' in full['radar']['label']
  assert full['obd2']['state'] == 'connected' and full['obd2']['label'] == 'OBD2 connected'
  assert full['phone']['state'] == 'connected' and full['phone']['label'] == 'NavPilot connected'

  partial = A.build_accessory_status(
    radar_enabled=True,
    radar_installed_corners=4,
    radar_reporting_corners=2,
    phone_paired=True,
    phone_connected=False,
    now=15.0,
  )
  assert partial['radar']['state'] == 'searching' and '2/4' in partial['radar']['label']
  assert partial['phone']['state'] == 'searching' and partial['phone']['label'] == 'NavPilot searching'
