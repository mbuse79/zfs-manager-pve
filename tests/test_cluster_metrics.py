import pytest
from zfsm_control import ControlError
from zfsm_cluster_metrics import analyze,thresholds


def test_defaults_separate_from_existing_local_emergency_settings():
    assert thresholds()=={'warning':75,'critical':85,'forecast_hours':24}
    with pytest.raises(ControlError):thresholds({'warning':90,'critical':80,'forecast_hours':24})


def test_growth_and_pool_health_and_nonadditive_accounting():
    ds={'name':'rpool/data','guid':'1','used':200,'usedbysnapshots':20,'available':100,'reservation':5,'refreservation':0}
    ev={'node':'pve','datasets':[ds],'configs':[],'resources':[],'native_jobs':[]}
    data=analyze(ev,[{'name':'rpool','size':1000,'allocated':860,'free':140,'health':'ONLINE'}],{'time':100,'datasets':{'1':100}},now=200)
    assert data['pools'][0]['severity']=='critical'
    assert data['datasets'][0]['growth_bytes_per_second']==1
    assert data['datasets'][0]['forecast_additional_bytes']==86400
    assert data['datasets'][0]['replica_bytes']==0


def test_pool_allocation_forecast_and_refreservation_are_distinct():
    ds={'name':'rpool/data','guid':'1','used':900,'usedbydataset':100,'usedbysnapshots':20,'usedbyrefreservation':780}
    ev={'node':'pve','datasets':[ds],'configs':[],'resources':[],'native_jobs':[]}
    data=analyze(ev,[{'name':'rpool','size':1000,'allocated':700,'free':300,'health':'ONLINE'}],{'time':100,'datasets':{'1':100},'pools':{'rpool':600}},now=200)
    assert data['datasets'][0]['own_data_and_snapshots_bytes']==120
    assert data['datasets'][0]['growth_bytes_per_second']==.2
    assert data['pools'][0]['growth_bytes_per_second']==1
    assert data['pools'][0]['seconds_to_critical_estimate']==150
