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
  assert O.decode('010C', b'\x1a\xf8') == ('rpm', 1726.0)
  assert O.decode('0105', b'\x7b') == ('coolant_c', 83.0)
  assert O.decode('010C', b'\x1a') is None            # too short
  assert O.decode('01FF', b'\x00') is None            # not a known PID
