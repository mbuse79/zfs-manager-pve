import json,os,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]


def test_control_actual_perl_taint_rbac_and_fixed_worker_arguments():
    env={**os.environ,'ZFSM_CONTROL_TEST_NODE':'fixture','ZFSM_CONTROL_TEST_OP':'rule-save','ZFSM_CONTROL_TEST_PAYLOAD':json.dumps({'scope':'vm','target':'430','keep':json.dumps(dict(zip(('frequent','hourly','daily','weekly','monthly','yearly'),(0,0,3,0,0,0))))}),'PYTHONPATH':'/tmp/untrusted'}
    schedule={label:{'enabled':label=='daily','every':6 if label=='daily' else 1,'unit':'hours'} for label in ('frequent','hourly','daily','weekly','monthly','yearly')}
    payload=json.loads(env['ZFSM_CONTROL_TEST_PAYLOAD']);payload['schedule']=json.dumps(schedule);env['ZFSM_CONTROL_TEST_PAYLOAD']=json.dumps(payload)
    cp=subprocess.run(['perl','-T','-I'+str(ROOT/'src'),str(ROOT/'tests/perl_taint_control.pl')],env=env,capture_output=True,text=True,timeout=30)
    assert cp.returncode==0,cp.stdout+cp.stderr
    args=json.loads(next(line for line in cp.stdout.splitlines() if line.startswith('[')))
    assert args[0]=='rule-save' and args[-1]=='--confirm' and args[args.index('--target')+1]=='430'
    assert json.loads(args[args.index('--schedule')+1])==schedule
    assert 'PASS:' in cp.stdout
