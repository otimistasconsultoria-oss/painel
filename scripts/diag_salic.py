import json, urllib.request, os
U=["http://api.salic.cultura.gov.br/doc/","http://api.salic.cultura.gov.br/v1/","http://api.salic.cultura.gov.br/v1/incentivadores/?limit=2","http://api.salic.cultura.gov.br/v1/incentivadores/?limit=2&cgccpf=33000167000101","https://api.salic.cultura.gov.br/v1/incentivadores/?limit=2","http://api.salic.cultura.gov.br/v1/projetos/?limit=1","https://versalic.cultura.gov.br/"]
out={}
for u in U:
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"painel-otimistas"}),timeout=40)
        out[u]=[r.status,r.read(1500).decode("utf-8","replace")]
    except Exception as e:
        out[u]=["erro",str(e)[:300]]
json.dump(out,open("dados/diag-salic.json","w"),ensure_ascii=False,indent=1)
print(json.dumps({k:v[0] for k,v in out.items()},indent=1))
