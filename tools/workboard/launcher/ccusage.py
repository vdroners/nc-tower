import json,sys,datetime
log,name,model=sys.argv[1:4]; r={}
for l in open(log,errors='ignore'):
    try: d=json.loads(l)
    except: continue
    if d.get('type')=='result': r=d
u=r.get('usage',{})
print(','.join(str(x) for x in [datetime.datetime.now().isoformat(timespec='minutes'),name,model,r.get('num_turns',''),u.get('input_tokens',''),u.get('output_tokens',''),u.get('cache_read_input_tokens',''),r.get('total_cost_usd',''),r.get('subtype','')]))
