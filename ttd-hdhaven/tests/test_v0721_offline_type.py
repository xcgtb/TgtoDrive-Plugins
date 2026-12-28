import importlib.util, pathlib
spec=importlib.util.spec_from_file_location('p',pathlib.Path(__file__).parent.parent/'plugin.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def row(pan): return {'pan_type':pan,'slug':'s1','unlock_points':0,'price_state':'free','title':'x'}
def test_offline_type_separate():
 i=m._quote_item(row('ed2k'),{}); assert i['provider']=='115' and i['resource_type']=='ed2k' and i['target_provider']=='115'
 i=m._quote_item(row('115'),{}); assert i['resource_type']=='115'
