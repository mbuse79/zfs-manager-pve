# SPDX-License-Identifier: AGPL-3.0-only
"""Pure rendering. Never contact an endpoint."""
from pathlib import Path
import source_offer as so
M,R,I=so.PRODUCTS
API={M:'PVE/API2/ZFSSnapshotViewer.pm',R:'PVE/API2/ZFSReplicationManager.pm'}
CLI={M:'zfsm_cli.py',R:'cli_entry.py'}
def metadata(product,info):
    if not info:return {'product':product,'status':'review-only'}
    so.component(product,info)
    return dict(product=product,status='available',version=info['version'],source_url=info['url'],
                source_sha256=info['sha'],commit=info['commit'],manifest_sha256=info['build'])
def route(product,info=None):
    data=metadata(product,info)
    props=', '.join(k+" => {type=>'string'"+(", optional=>1" if k not in ('status','product') else '')+"}" for k in ('product','status','version','source_url','source_sha256','commit','manifest_sha256'))
    raw=so.canonical(data).decode()
    so.need(not any(c in raw for c in ("'",'\\','<','>','?','#','&')),'unsafe metadata')
    return """# BEGIN SOURCE-OFFER-2
__PACKAGE__->register_method({
    name => 'source_offer', path => 'source-offer', method => 'GET',
    protected => 1, proxyto => 'node',
    description => 'Free complete corresponding source for this build. Kostenloser kompletter Quellcode dieser Version.',
    permissions => {check => ['perm','/nodes/{node}',['Sys.Audit','Sys.Modify'],any=>1]},
    parameters => {additionalProperties => 0, properties => {node => get_standard_option('pve-node')}},
    returns => {type => 'object', additionalProperties => 0, properties => {PROPERTIES}},
    code => sub {
        my ($p)=@_;
        require PVE::INotify;
        die "INVALID_SOURCE_REQUEST\\n" unless ref($p) eq 'HASH' && keys(%$p)==1
            && defined($p->{node}) && !ref($p->{node}) && $p->{node} eq PVE::INotify::nodename();
        return JSON::PP::decode_json('PAYLOAD');
    },
});
# END SOURCE-OFFER-2
""".replace('PROPERTIES',props).replace('PAYLOAD',raw)
def cli(product,info=None):
    raw=so.canonical(metadata(product,info)).decode()
    return """# BEGIN SOURCE-OFFER-2
if __name__ == '__main__' and sys.argv[1:2] == ['source-offer']:
    if len(sys.argv) != 2:
        raise SystemExit(2)
    print(%r)
    raise SystemExit(0)
# END SOURCE-OFFER-2
"""%raw
def inject(text,product,kind,info=None):
    marker='\n1;' if kind=='api' else '\nimport sys\n'
    if kind=='cli' and text.startswith('import sys\n'):marker='import sys\n'
    fn=route if kind=='api' else cli
    if '# BEGIN SOURCE-OFFER-2' in text:
        so.need(info and text.count(fn(product))==1,'offer template drift')
        text=text.replace(fn(product),'')
    so.need((text.rstrip().endswith(marker) if kind=='api' else text.count(marker)==1) and '# BEGIN SOURCE-OFFER-2' not in text,'unexpected module')
    if kind=='api':
        so.need("source-offer" not in text and 'source_offer' not in text,'conflicting endpoint')
        return text.rpartition(marker)[0]+'\n'+fn(product,info)+'1;'+text.rpartition(marker)[2]
    return text.replace(marker,marker+fn(product,info))
def runtime(folder,product):
    return folder/'src' if product==M and (folder/'build_deb.sh').is_file() else folder/'package/usr/lib'/product
def preview(text,product,info=None):
    marker='SOURCE_OFFER=None # NORMAL_SOURCE_OFFER_TEMPLATE'
    so.need(text.count(marker)==1,'active preview source-offer template drift')
    data=metadata(product,info)
    data['scope']='local-owned-functional-preview';data['full_release']=False
    return text.replace(marker,'SOURCE_OFFER='+repr(data)+' # NORMAL_SOURCE_OFFER_RENDERED')

def rendered(folder,product,info=None):
    d=runtime(folder,product)
    ui=so.PRODUCTS[product]
    return {ui:so.inject((d/ui).read_text(),product,info).encode(),
        API[product]:inject((d/API[product]).read_text(),product,'api',info).encode(),
        CLI[product]:inject((d/CLI[product]).read_text(),product,'cli',info).encode(),
        'readonly_preview.py':preview((d/'readonly_preview.py').read_text(),product,info).encode()}
