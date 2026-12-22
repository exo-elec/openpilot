"""ALCC cannot create safety authority; it consumes the live Panda contract."""

# Immediate-disable events about the cruise state, not about steering. Honda and Toyota raise them continuously
# while cruise is only armed, which is exactly when ALCC steers alone.
CRUISE_STATE_EVENTS = ('cruiseDisabled', 'speedTooLow')


def event_disables(onroad_events) -> tuple[bool, bool]:
  """(immediate, soft): what the current events ask of ALCC.

  In ALCC-only driving selfdriveState never reaches softDisabling, so ALCC has to read the events itself. NO_ENTRY and
  USER_DISABLE are left out on purpose: a brake press carries both, and ALCCBrakeMode decides what the brake does.
  """
  immediate = any(e.immediateDisable and str(e.name) not in CRUISE_STATE_EVENTS for e in onroad_events)
  return immediate, any(e.softDisable for e in onroad_events)


def car_steering_ok(CS) -> bool:
  """Car state in which ALCC may steer. ESP events arrive as soft-disable events, so they get the usual 3 s warning."""
  return not (not CS.canValid or CS.canTimeout or CS.vehicleSensorsInvalid or CS.steerFaultTemporary or CS.steerFaultPermanent or
              CS.seatbeltUnlatched or CS.doorOpen or CS.parkingBrake)


def _has_relay_malfunction(state) -> bool:
  faults = getattr(state, 'faults', None) or ()
  return any(str(f) == 'relayMalfunction' for f in faults)


def lateral_authorized(states, configs, alternative_experience, fresh):
  if not fresh or not configs or len(states) < len(configs):
    return False
  # Any excess panda beyond configs must be silent/noOutput (matching selfdrived.py).
  for extra in list(states)[len(configs):]:  # capnp lists cannot be sliced
    if str(extra.safetyModel) not in ('noOutput', 'silent'):
      return False
  active = False
  for state, config in zip(states, configs, strict=False):
    # noOutput/silent configurations cannot authorize steering.
    if str(config.safetyModel) in ('noOutput', 'silent'):
      continue
    active = True
    if (state.safetyModel != config.safetyModel or state.safetyParam != config.safetyParam or
        state.alternativeExperience != alternative_experience or not state.controlsAllowed or
        getattr(state, 'safetyRxChecksInvalid', False) or
        getattr(state, 'heartbeatLost', False) or
        _has_relay_malfunction(state)):
      return False
  return active
