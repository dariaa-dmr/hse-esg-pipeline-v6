"""Fixed-endpoint provider acquisition; immutable evidence, bounded retries, no publication."""
import getpass, hashlib, json, os, sys, tempfile, time, warnings
from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace
from datetime import datetime, timezone
import requests
from hse_v6_secrets.vault import SecretVault, ENV_MASTER
from hse_v6_secrets.errors import SecretVaultError
from .productization import canonical, register_import
from .control_read import Reader
from .operations import exclusive_lock

KEYS={'dadata':('dadata.api_key','dadata.secret'),'yandexgpt':('yandexgpt.api_key','yandexgpt.folder_id')}
ENDPOINTS={'dadata':'https://suggestions.dadata.ru/suggestions/api/4_1/rs/findById/party','yandexgpt':'https://ai.api.cloud.yandex.net/foundationModels/v1/completion'}
class ProviderError(Exception):
    def __init__(self,code,retryable=False,*,diagnostics=None): self.code=code;self.retryable=retryable;self.diagnostics=diagnostics or {};super().__init__(code)
def yandex_auth_diagnostics(status,raw,values):
    """Closed vocabulary only. Never retain message/details/body or account identifiers."""
    result={'http_status':status}
    if len(raw)>65536:return result
    try:
        obj=json.loads(raw)
        if not isinstance(obj,dict):return result
        error=obj.get('error',obj)
        if not isinstance(error,dict):return result
        code=error.get('code')
        classes={7:'PERMISSION_DENIED',16:'UNAUTHENTICATED',
                 'PERMISSION_DENIED':'PERMISSION_DENIED','UNAUTHENTICATED':'UNAUTHENTICATED'}
        classification=classes.get(code) if type(code) in (int,str) else None
        if classification and not any(value and value in classification for value in values.values()):
            result['provider_error_class']=classification
    except (ValueError,TypeError,RecursionError):pass
    return result
def digest(value): return hashlib.sha256(canonical(value)).hexdigest()
def hidden(prompt):
    if sys.platform=='win32':
        from .windows_secret_input import read_secret
        try:return read_secret(prompt)
        except (OSError,EOFError):raise ProviderError('WINDOWS_SECURE_INPUT_UNAVAILABLE_OR_CANCELLED') from None
    if not sys.stdin.isatty(): raise ProviderError('HIDDEN_INTERACTIVE_INPUT_REQUIRED')
    with warnings.catch_warnings():
        warnings.simplefilter('error',getpass.GetPassWarning)
        return getpass.getpass(prompt)
@contextmanager
def vault_session(root,interactive=False):
    supplied=False
    if interactive and (Path(root)/'runtime/secrets_vault.enc').exists() and not os.environ.get(ENV_MASTER):
        os.environ[ENV_MASTER]=hidden('Vault master key: ');supplied=True
    try: yield SecretVault(Path(root)/'runtime/secrets_vault.enc')
    finally:
        if supplied:os.environ.pop(ENV_MASTER,None)
def credentials(vault):
    values={};statuses={}
    for provider,names in KEYS.items():
        errors=[]
        for name in names:
            try:values[name]=vault.get(name)
            except SecretVaultError as e:errors.append(e.code)
        statuses[provider]='CONFIGURED' if not errors else sorted(errors)[0]
    return values,statuses
def secrets(root,action,name=None):
    if action=='init':
        if (Path(root)/'runtime/secrets_vault.enc').exists():raise ProviderError('SECRET_VAULT_EXISTS')
        previous=os.environ.get(ENV_MASTER)
        try:
            if not previous:
                value=hidden('New vault master key: ')
                if not value or value!=hidden('Repeat master key: '):raise ProviderError('MASTER_CONFIRMATION_MISMATCH')
                os.environ[ENV_MASTER]=value
            SecretVault.init(Path(root)/'runtime/secrets_vault.enc')
        finally:
            if previous is None:os.environ.pop(ENV_MASTER,None)
        return {'status':'INITIALIZED'}
    with vault_session(root,True) as vault:
        if action=='set':
            if name not in sum((list(v) for v in KEYS.values()),[]):raise ProviderError('UNKNOWN_SECRET_NAME')
            vault.set(name,hidden(name+': '));return {'status':'STORED','name':name}
        if action=='status':return {'providers':credentials(vault)[1]}
        raise ProviderError('SECRET_ACTION_REQUIRED')
class ProviderStore:
    def __init__(self,root,values=None,*,allow_live=False,transport=None,sleep=time.sleep,revision='default'):
        self.root=Path(root);self.values=values or {};self.allow_live=allow_live;self.transport=transport;self.sleep=sleep;self.revision=revision
        self.counts={p:dict.fromkeys(['requested','cached','succeeded','failed','retried','skipped_by_authorization'],0) for p in KEYS};self.events=[];self.refs=[]
    def save(self,name,data,kind):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/name;p.write_bytes(data);aid=register_import(self.root,p,kind)
        self.refs.append(aid);return aid
    def post(self,provider,payload,headers):
        if provider=='yandexgpt' and self.transport is None:
            raise ProviderError('YANDEX_EMERGENCY_DISABLED')
        if self.transport:return self.transport(provider,payload,headers)
        if not self.allow_live:raise ProviderError('LIVE_DISABLED')
        try:
            with requests.Session() as session:
                session.trust_env=False
                r=session.post(ENDPOINTS[provider],json=payload,headers=headers,timeout=(10,60),allow_redirects=False)
                return r.status_code,r.content
        except requests.Timeout:raise ProviderError('TIMEOUT',True) from None
        except requests.RequestException:raise ProviderError('TRANSPORT_ERROR',True) from None
    def request(self,provider,payload,validate,wire_payload=None):
        try:return self._request(provider,payload,validate,wire_payload)
        except ProviderError as e:
            self.counts[provider]['failed']+=1;self.events.append(dict(provider=provider,status=e.code,**e.diagnostics));raise
        except Exception:
            self.counts[provider]['failed']+=1;self.events.append(dict(provider=provider,status='LOCAL_ACQUISITION_ERROR'));raise ProviderError('LOCAL_ACQUISITION_ERROR') from None
    def _request(self,provider,payload,validate,wire_payload):
        if provider=='yandexgpt' and self.transport is None:
            raise ProviderError('YANDEX_EMERGENCY_DISABLED')
        if not all(self.values.get(k) for k in KEYS[provider]):raise ProviderError('CREDENTIALS_NOT_CONFIGURED')
        key=digest(dict(contract='LIVE_PROVIDER_V1',endpoint=ENDPOINTS[provider],payload=payload,account=digest({k:self.values[k] for k in KEYS[provider]}),revision=self.revision))
        directory=self.root/'runtime/provider_cache'/provider/key;directory.mkdir(parents=True,exist_ok=True)
        cache=directory/'success.json';intent=directory/'inflight.json'
        with exclusive_lock(directory/'request.lock'):
            if cache.exists():
                entry=json.loads(cache.read_text(encoding='utf-8'));reader=Reader(self.root)
                raw={k:reader.content(v) for k,v in entry.items()}
                meta=json.loads(raw['metadata']);req=json.loads(raw['request'])
                if meta.get('cache_key')!=key or meta.get('request')!=entry['request'] or meta.get('response')!=entry['response'] or req.get('request_digest')!=digest(payload):raise ProviderError('CACHE_CONTRACT_MISMATCH')
                obj=json.loads(raw['response']);validate(obj);self.refs.extend(entry.values());self.counts[provider]['cached']+=1;self.events.append(dict(provider=provider,status='CACHED',cache_key=key));return obj
            if intent.exists():raise ProviderError('UNKNOWN_PREVIOUS_REQUEST_OUTCOME')
            if not self.allow_live and self.transport is None:raise ProviderError('LIVE_DISABLED')
            request=self.save('request.json',canonical(dict(provider=provider,endpoint=ENDPOINTS[provider],payload=payload,request_digest=digest(payload),revision=self.revision)),'LIVE_PROVIDER_REQUEST')
            headers={'Authorization':('Token ' if provider=='dadata' else 'Api-Key ')+self.values[KEYS[provider][0]],'Content-Type':'application/json','Accept':'application/json','Accept-Encoding':'identity'}
            for attempt in range(3):
                intent.write_bytes(canonical(dict(request=request,started_at=datetime.now(timezone.utc).isoformat())))
                self.counts[provider]['requested']+=1
                try:
                    status,raw=self.post(provider,wire_payload or payload,headers)
                    if status!=200:raise ProviderError('AUTH_FAILED' if status in (401,403) else 'RATE_LIMIT' if status==429 else 'PROVIDER_HTTP_'+str(status),status==429 or status>=500,diagnostics=yandex_auth_diagnostics(status,raw,self.values) if provider=='yandexgpt' and status in (401,403) else None)
                    if any(value.encode() in raw for value in self.values.values() if value):raise ProviderError('SECRET_ECHO_BLOCKED')
                    response=self.save('response.json',raw,'LIVE_PROVIDER_RAW_RESPONSE')
                    try:obj=json.loads(raw);validate(obj)
                    except (ValueError,TypeError,KeyError,IndexError,AttributeError):raise ProviderError('MALFORMED_RESPONSE') from None
                    metadata=self.save('metadata.json',canonical(dict(provider=provider,http_status=status,attempt=attempt+1,retrieved_at=datetime.now(timezone.utc).isoformat(),request=request,response=response,cache_key=key)),'LIVE_PROVIDER_METADATA')
                    tmp=directory/'success.tmp';tmp.write_bytes(canonical(dict(request=request,response=response,metadata=metadata)));tmp.replace(cache);intent.unlink();self.counts[provider]['succeeded']+=1;self.events.append(dict(provider=provider,status='SUCCESS',cache_key=key));return obj
                except ProviderError as e:
                    ambiguous=provider=='yandexgpt' and e.code in {'TIMEOUT','TRANSPORT_ERROR'}
                    if not ambiguous:intent.unlink(missing_ok=True)
                    self.events.append(dict(provider=provider,status=e.code,attempt=attempt+1,cache_key=key,**e.diagnostics))
                    if e.retryable and not ambiguous and attempt<2:self.counts[provider]['retried']+=1;self.sleep(attempt+1)
                    else:raise
    def dadata(self,inn):
        def validate(obj):
            if not isinstance(obj,dict) or not isinstance(obj.get('suggestions'),list) or len(obj['suggestions'])>1:raise ValueError()
            for item in obj['suggestions']:
                data=item['data']
                if data['inn']!=inn or not isinstance(data['name'],dict) or not isinstance(data['state'],dict):raise ValueError()
        return self.request('dadata',dict(query=inn,branch_type='MAIN',count=1),validate)
class CachedYandex:
    def __init__(self,store):
        self.store=store;self.cfg=SimpleNamespace(model_uri='gpt://<vault-folder>/yandexgpt/latest',temperature=0,max_tokens=2000)
    def complete(self,system,user):
        document=json.loads(user);mapping={}
        for fact in document['facts']:
            old=fact['fact_id'];new='DF_'+digest({k:v for k,v in fact.items() if k!='fact_id'})
            if new in mapping:raise ProviderError('DUPLICATE_AUTHORIZED_FACT')
            mapping[new]=old;fact['fact_id']=new
        payload=dict(modelUri=self.cfg.model_uri,completionOptions=dict(stream=False,temperature=0,maxTokens='2000'),messages=[dict(role='system',text=system),dict(role='user',text=json.dumps(document,ensure_ascii=False,sort_keys=True))])
        self.store.save('authorized_prompt_link.json',canonical(dict(system=system,user=user,wire_fact_ids=mapping,wire_request_digest=digest(payload))),'AUTHORIZED_PROMPT_LINK')
        def validate(obj):
            text=obj['result']['alternatives'][0]['message']['text']
            if not isinstance(text,str) or not text.strip():raise ValueError()
        wire=dict(payload,modelUri='gpt://'+self.store.values.get('yandexgpt.folder_id','')+'/yandexgpt/latest')
        raw=self.store.request('yandexgpt',payload,validate,wire)['result']['alternatives'][0]['message']['text']
        try:
            result=json.loads(raw)
            for sentence in result['sentences']:sentence['fact_ids']=[mapping.get(k,k) for k in sentence['fact_ids']]
            return json.dumps(result,ensure_ascii=False)
        except (ValueError,KeyError,TypeError):return raw
