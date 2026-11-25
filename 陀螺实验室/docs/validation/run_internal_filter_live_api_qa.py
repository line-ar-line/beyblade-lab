"""Verify opt-in against the already running loopback server; not a battle score."""
import asyncio
from datetime import datetime
import hashlib
import json
from pathlib import Path

import aiohttp

HERE = Path(__file__).resolve().parent
EXPECTED_POLICY = '57a44126e02d54d879abb5197cb9559a4f001ea07640cdaa475af665c141ec5e'
EXPECTED_IMPLEMENTATION = 'ace9188b9cb25a1886fbf0f0f45282a4e7012b7be96122a91bfa11b201af3dfc'


async def response(ws, expected, request_id):
    while True:
        message = await ws.receive_json(timeout=20)
        if message.get('type') == 'error':
            raise RuntimeError(message)
        if message.get('type') == expected and message.get('requestId') == request_id:
            return message


def settings(config, request_id, enabled):
    return dict(
        command='reset', requestId=request_id, timeScale=.1,
        assemblies=config['configs'], launches=config['launches'], arena=config['arena'],
        collisionGeometry=dict(method='cad-loft', quality='study', maxPieces=128, roles=['ring'], useCadPartitions=False),
        simulationPrecision=dict(preset='study', baseTimestep=1/12000, maxAngleStepDegrees=1,
                                 minContactScaleMm=1.2, integrator='RK4', multiCCD=False, nativeCCD=True),
        internalRingContactFilter=dict(enabled=enabled, probeDistanceM=1e-6), diagnosticsLevel='none',
    )


def check(frame, enabled):
    status = frame['stats']['internalRingContactFilter']
    assert status['enabled'] is enabled and status['active'] is enabled
    assert status['closed'] is False and status['invalid'] is False
    assert status['probeDistanceM'] == 1e-6
    assert status['policyHash'] == EXPECTED_POLICY
    assert status['implementationHash'] == EXPECTED_IMPLEMENTATION
    assert frame['stats']['simulationPrecision']['integrator'] == 'RK4'
    return dict(time=frame['time'], actualFilter=status, precision=frame['stats']['simulationPrecision'])


async def main():
    config_path = HERE/'internal-filter-gui-enabled-config-20261123.json'
    config = json.loads(config_path.read_text())
    result = dict(kind='live-loopback-protocol-qa-not-design-comparison',
                  observedAt=datetime.now().astimezone().isoformat(),
                  inputConfigSha256=hashlib.sha256(config_path.read_bytes()).hexdigest())
    async with aiohttp.ClientSession() as client:
        async with client.get('http://127.0.0.1:5187/health') as health:
            result['health'] = await health.json()
            assert result['health']['capabilities']['internalRingContactFilter'] is True
        async with client.ws_connect('http://127.0.0.1:5187/ws', origin='http://127.0.0.1:5186') as a:
            await a.send_json(settings(config, 1001, True))
            initial_a = await response(a, 'ready', 1001)
            result['enabledReady'] = check(initial_a, True)
            assert result['enabledReady']['actualFilter']['callbackCalls'] == 0
            async with client.ws_connect('http://127.0.0.1:5187/ws', origin='http://127.0.0.1:5186') as b:
                await b.send_json(settings(config, 1002, False))
                result['disabledReady'] = check(await response(b, 'ready', 1002), False)
                await a.send_json(dict(command='step', seconds=.005))
                result['enabledAfterStep'] = check(await response(a, 'frame', 1001), True)
                assert result['enabledAfterStep']['time'] > 0
                assert result['enabledAfterStep']['actualFilter']['callbackCalls'] > 0
                await b.send_json(dict(command='step', seconds=.005))
                result['disabledAfterStep'] = check(await response(b, 'frame', 1002), False)
                assert result['disabledAfterStep']['time'] > 0
                assert result['disabledAfterStep']['actualFilter']['callbackCalls'] == 0
                await a.send_json(settings(config, 1003, False))
                result['enabledSessionResetOff'] = check(await response(a, 'ready', 1003), False)
            await a.send_json(settings(config, 1004, True))
            result['reEnabledAfterOtherSocketClose'] = check(await response(a, 'ready', 1004), True)
    result['passed'] = True
    destination = HERE/'internal-filter-live-api-qa-20261123.json'
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(dict(output=str(destination), passed=True,
                         callbacks=result['enabledAfterStep']['actualFilter']['callbackCalls']), ensure_ascii=False))


if __name__ == '__main__':
    asyncio.run(main())
