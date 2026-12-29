#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Pure explicit GUI/API conversion planning. No live writes. Only exact reviewed
PVE 9.3.1 exact known legacy markers are admitted; clean fresh hook insertion is not yet implemented.
Actual apply requires independent source release and exact preimage authorization.
"""
import hashlib,re
def sha(x):return hashlib.sha256(x).hexdigest()
def need(x,m):
 if not x:raise ValueError(m)
P='usr/share/pve-manager/js/pvemanagerlib.js'
N='usr/share/perl5/PVE/API2/Nodes.pm'
M='usr/share/perl5/PVE/API2/ZFSSnapshotViewer.pm'
R='usr/share/perl5/PVE/API2/ZFSReplicationManager.pm'
def block(text,b,e,replacement):
 need(text.count(b)==text.count(e)==1,"exact GUI preimage/marker required")
 start=text.index(b);end=text.index(e,start)+len(e);need(end>start,"marker order")
 return text[:start]+replacement+text[end:]
def perl(cls,product,query,entry_sha=None):
 if entry_sha is not None:need(type(entry_sha) is str and re.fullmatch(r"[a-f0-9]{64}",entry_sha),"exact entrypoint SHA required")
 pin_import="use Digest::SHA qw(sha256_hex);\nuse Fcntl qw(O_RDONLY O_NOFOLLOW);\n" if entry_sha else ""
 pin_check=("\n  for my $dir ('/usr','/usr/lib','/usr/lib/"+product+"') { my @d=lstat($dir); die \"Unsafe root entry directory\" unless @d && -d _ && ! -l _ && $d[4] == 0 && !($d[2] & 0022); }\n  sysopen(my $fh,$path,O_RDONLY|O_NOFOLLOW) or die \"Cannot open pinned entrypoint\"; binmode($fh); my @f=stat($fh); die \"Entrypoint identity drift\" unless @f && $f[0]==$s[0] && $f[1]==$s[1] && $f[7]<=1048576; my $sha=Digest::SHA->new(256)->addfile($fh)->hexdigest; close($fh); die \"Entrypoint SHA mismatch\" unless $sha eq '__ENTRY_SHA__';\n".replace('__ENTRY_SHA__',entry_sha) if entry_sha else "")
 manager=product=='pve-zfs-manager'
 allowed_query=" || $query eq 'snapshots'" if manager else ""
 page_handler=(r"""  if ($query eq 'capacity' || $query eq 'snapshots') {
    my $offset = $opts->{offset} // 0; my $limit = $opts->{limit} // ($query eq 'capacity' ? 10 : 100);
    die "Invalid read-only page" unless $offset =~ /\A[0-9]+\z/ && $offset<=200000 && $limit =~ /\A[0-9]+\z/ && $limit>=1 && $limit<=200;
    push @args, '--offset', "$offset", '--limit', "$limit";
    my $token=$opts->{'expected-sha256'};
    die "Page token required" if $offset && !defined($token);
    if (defined($token)) { die "Invalid page token" unless $token =~ /\A[a-f0-9]{64}\z/; push @args, '--expected-sha256', $token; }
    my $prefix=$opts->{'dataset-prefix'};
    if (defined($prefix)) { die "Invalid dataset filter" unless $query eq 'snapshots' && length($prefix)<=255 && $prefix =~ /\A[A-Za-z0-9_.:~\/-]+\z/; push @args, '--dataset-prefix', $prefix; }
  } else { die "Unexpected read-only arguments" if keys(%$opts); }
""" if manager else '  die "Unexpected read-only arguments" if keys(%$opts);\n')
 page_props=",offset=>{type=>'integer',optional=>1,minimum=>0,maximum=>200000},limit=>{type=>'integer',optional=>1,minimum=>1,maximum=>200},'expected-sha256'=>{type=>'string',optional=>1,maxLength=>64}" if manager else ""
 capacity_code="my ($p)=@_; my %args=%$p; delete $args{node}; return report('"+query+"',\\%args);" if manager else "return report('"+query+"',{});"
 snapshot_route=("""__PACKAGE__->register_method({name=>'normal_readonly_snapshots',path=>'snapshots',method=>'GET',protected=>1,proxyto=>'node',
 permissions=>{check=>['perm','/nodes/{node}',['Sys.Audit']]},description=>'Bounded read-only snapshot page; no activation.',
 parameters=>{additionalProperties=>0,properties=>{node=>get_standard_option('pve-node')"""+page_props+",'dataset-prefix'=>{type=>'string',optional=>1,maxLength=>255}}},\n returns=>{type=>'object',additionalProperties=>1},code=>sub { my ($p)=@_; my %args=%$p; delete $args{node}; return report('snapshots',\\%args); } });\n" if manager else '')
 return f"""package PVE::API2::{cls};
use strict; use warnings;
use base qw(PVE::RESTHandler);
use PVE::JSONSchema qw(get_standard_option);
use PVE::Tools qw(run_command);
use JSON::PP qw(decode_json);
{pin_import}# Explicit read-only conversion; no legacy writes, no scheduler or service actions.
sub report {{
  my ($query,$opts)=@_;
  die "Invalid fixed read-only command" unless $query eq '{query}' || $query eq 'source-offer'{allowed_query};
  die "Invalid read-only arguments" unless ref($opts) eq 'HASH';
  my @args=($query);
{page_handler}
  my $path='/usr/lib/{product}/readonly_preview.py';
  my @s=lstat($path);
  die "Untrusted read-only entrypoint" unless @s && -f _ && ! -l _ && $s[4] == 0 && !($s[2] & 0022);
  {pin_check}my $body='';
  local %ENV=(PATH=>'/usr/bin:/usr/sbin',LC_ALL=>'C');
  run_command(['/usr/bin/python3','-IB',$path,@args],timeout=>30,
       outfunc=>sub {{ $body .= $_[0]."\\n"; die "Bounded report exceeded" if length($body)>8_000_000; }});
  my $r=decode_json($body);
  die "Unexpected report" unless ref($r) eq 'HASH' && ($r->{{product}}//'') eq '{product}';
  die "Mutation report forbidden" if $query ne 'source-offer' && (!exists $r->{{actions_performed}} || $r->{{actions_performed}});
  return $r;
}}
__PACKAGE__->register_method({{name=>'normal_readonly_report',path=>'{query}',method=>'GET',protected=>1,proxyto=>'node',
 permissions=>{{check=>['perm','/nodes/{{node}}',['Sys.Audit']]}},
 description=>'Read-only local ZFS report; no activation.',
 parameters=>{{additionalProperties=>0,properties=>{{node=>get_standard_option('pve-node'){page_props}}}}},
 returns=>{{type=>'object',additionalProperties=>1}},code=>sub {{ {capacity_code} }} }});
{snapshot_route}
__PACKAGE__->register_method({{name=>'source_offer',path=>'source-offer',method=>'GET',protected=>1,proxyto=>'node',
 permissions=>{{check=>['perm','/nodes/{{node}}',['Sys.Audit']]}},
 description=>'Corresponding source information only.',
 parameters=>{{additionalProperties=>0,properties=>{{node=>get_standard_option('pve-node')}}}},
 returns=>{{type=>'object',additionalProperties=>1}},code=>sub {{ return report('source-offer',{{}}); }} }});
1;
"""
def manager_panel(title,id,route):
 return """        // BEGIN BUMAVORY NORMAL READONLY ID
        if (caps.nodes['Sys.Audit']) {
            (function(){
                var load=function(p,mode,offset,token,prefix){
                    if(!p||p.destroyed||p.normalBusy)return;p.normalBusy=true;
                    var refresh=p.down('#normal-refresh'),next=p.down('#normal-next'),prev=p.down('#normal-prev');
                    [refresh,next,prev].forEach(function(b){b.setDisabled(true);});
                    var params={offset:offset,limit:mode==='capacity'?50:100};
                    if(token)params['expected-sha256']=token;
                    if(mode==='snapshots'&&prefix)params['dataset-prefix']=prefix;
                    Proxmox.Utils.API2Request({url:'/nodes/'+encodeURIComponent(nodename)+'/ROUTE/'+mode,method:'GET',params:params,timeout:45000,
                      success:function(res){if(p.destroyed)return;p.normalBusy=false;refresh.setDisabled(false);var d=res.result.data||{},body=mode==='capacity'?d.capacity:d.snapshot_page,pg=body&&body.page;
                        p.normalMode=mode;p.normalOffset=offset;p.normalPrefix=prefix;p.normalToken=pg&&pg.expected_sha256;p.normalNext=pg&&pg.next_offset;p.normalLimit=params.limit;
                        p.update('<pre>'+Ext.String.htmlEncode(JSON.stringify(d,null,2))+'</pre>');
                        prev.setDisabled(!pg||offset===0||!p.normalToken);next.setDisabled(!pg||p.normalNext===null||p.normalNext===undefined||!p.normalToken);},
                      failure:function(){if(p.destroyed)return;p.normalBusy=false;refresh.setDisabled(false);p.update('<p>Read-only report unavailable; refresh first page.</p>');}});
                };
                me.items.push({xtype:'panel',title:'TITLE',itemId:'ID',iconCls:'fa fa-database',bodyPadding:10,scrollable:true,
                    html:'<p>Read-only preview. No automatic jobs or storage changes.</p>',tbar:[
                      {text:gettext('Refresh'),itemId:'normal-refresh',iconCls:'fa fa-refresh',handler:function(b){var p=b.up('#ID');load(p,p.normalMode||'capacity',0,null,p.down('#normal-prefix').getValue()||'');}},
                      {text:gettext('Capacity'),handler:function(b){var p=b.up('#ID');load(p,'capacity',0,null,'');}},
                      {text:gettext('Snapshots'),handler:function(b){var p=b.up('#ID');load(p,'snapshots',0,null,p.down('#normal-prefix').getValue()||'');}},
                      {xtype:'textfield',itemId:'normal-prefix',emptyText:'Dataset prefix (snapshots)',width:190},
                      {text:gettext('Previous'),itemId:'normal-prev',disabled:true,handler:function(b){var p=b.up('#ID');load(p,p.normalMode,Math.max(0,p.normalOffset-p.normalLimit),p.normalToken,p.normalPrefix);}},
                      {text:gettext('Next'),itemId:'normal-next',disabled:true,handler:function(b){var p=b.up('#ID');load(p,p.normalMode,p.normalNext,p.normalToken,p.normalPrefix);}}
                    ]});
            })();
        }
        // END BUMAVORY NORMAL READONLY ID""".replace('TITLE',title).replace('ID',id).replace('ROUTE',route)
def panel(title,id,route,query):
 if query=='capacity':return manager_panel(title,id,route)
 return f"""        // BEGIN BUMAVORY NORMAL READONLY {id}
        if (caps.nodes['Sys.Audit']) {{
            me.items.push({{xtype:'panel',title:'{title}',itemId:'{id}',
                iconCls:'fa fa-database',bodyPadding:10,scrollable:true,
                html:'<p>Read-only preview. No automatic jobs or storage changes.</p>',
                tbar:[{{text:gettext('Refresh'),iconCls:'fa fa-refresh',
                    handler:function(btn){{var p=btn.up('#{id}');
                        if(!p||p.destroyed||p.normalBusy)return;p.normalBusy=true;btn.setDisabled(true);
                        Proxmox.Utils.API2Request({{url:'/nodes/'+encodeURIComponent(nodename)+'/{route}/{query}',method:'GET',timeout:45000,
                          success:function(res){{if(p.destroyed)return;p.normalBusy=false;btn.setDisabled(false);p.update('<pre>'+Ext.String.htmlEncode(JSON.stringify(res.result.data,null,2))+'</pre>');}},
                          failure:function(){{if(p.destroyed)return;p.normalBusy=false;btn.setDisabled(false);p.update('<p>Read-only report unavailable.</p>');}}}});
                    }}
                }}] }});
        }}
        // END BUMAVORY NORMAL READONLY {id}"""

def plan(old,products,expected,pve_version):
 need(pve_version=='9.3.1' and type(products) is list and products and set(products)<= {'manager','replication'} and len(set(products))==len(products),"exact GUI preimage/marker required")
 required={P,N}|({M} if 'manager' in products else set())|({R} if 'replication' in products else set())
 need(set(old)==required==set(expected),"exact GUI preimage/marker required")
 need(all(type(old[k]) is bytes and sha(old[k])==expected[k] for k in required),"exact GUI preimage/marker required")
 # Existing route imports remain exact; no rewrite of PVE Nodes.pm in legacy conversion.
 nodes=old[N].decode();s=old[P].decode();new=dict(old)
 if 'manager' in products:
  need(nodes.count('use PVE::API2::ZFSSnapshotViewer;')==1 and nodes.count("path => 'zfsmanager-ro'")==1,"exact GUI preimage/marker required")
  s=block(s,'        // BEGIN PVE-ZFS-MANAGER-READONLY-HELPERS-v0.4.0b','        // END PVE-ZFS-MANAGER-READONLY-HELPERS-v0.4.0b','')
  s=block(s,'        // BEGIN PVE-ZFS-MANAGER-READONLY-v1.0.0-rc9','        // END PVE-ZFS-MANAGER-READONLY-v1.0.0-rc9',panel('ZFS Manager (Read-only)','zfsmanager-readonly','zfsmanager-ro','capacity'))
  new[M]=perl('ZFSSnapshotViewer','pve-zfs-manager','capacity').encode()
 if 'replication' in products:
  need(nodes.count('use PVE::API2::ZFSReplicationManager;')==1 and nodes.count("path => 'zfs-replication'")==1,"exact GUI preimage/marker required")
  s=block(s,'        // BEGIN PVE-ZRM-NODE-v1','        // END PVE-ZRM-NODE-v1',panel('ZFS Replication Manager (Read-only)','zfsrm-normal-readonly','zfs-replication','inventory'))
  new[R]=perl('ZFSReplicationManager','pve-zfs-replication-manager','inventory').encode()
 new[P]=s.encode()
 return new,{'scope':'explicit-readonly-legacy-conversion','pve_version':pve_version,'scheduler_changes':False,'products':products,'files':{k:{'before':expected[k],'after':sha(new[k])} for k in sorted(required)}}
# Independently verified exact upstream PVE 9.3.1 files; unknown versions/patches fail closed.
PVE931_CLEAN={P:'9a4bdfe7f8d0519c8e80e63918ba56fbe26ed907adafbeeb98cae8c1c95a7665',N:'166a9a55dcdd06eae95ca19c0e5900cb052f3016e982ebaa98a9894e8fef7ad5'}
def plan_fresh(old,products,pve_version,entry_hashes):
 need(pve_version=='9.3.1' and type(products) is list and products and set(products)<={'manager','replication'} and len(set(products))==len(products),'exact supported GUI product/version')
 need(type(entry_hashes) is dict and set(entry_hashes)==set(products) and all(type(h) is str and re.fullmatch(r'[a-f0-9]{64}',h) for h in entry_hashes.values()),'entrypoint hashes exactly selected products')
 need(set(old)=={P,N} and all(type(old[k]) is bytes and sha(old[k])==PVE931_CLEAN[k] for k in old),'exact independent upstream preimage required')
 nodes=old[N].decode();js=old[P].decode()
 import_anchor='use PVE::API2::VZDump;\n'
 route_anchor="__PACKAGE__->register_method({\n    name => 'index',\n    path => '',\n    method => 'GET',\n    permissions => { user => 'all' },\n    description => \"Node index.\","
 class_anchor="Ext.define('PVE.node.Config', {"
 anchor="""        if (caps.nodes['Sys.Audit']) {
            me.items.push(
                {
                    xtype: 'proxmoxNodeServiceView',"""
 need(nodes.count(import_anchor)==nodes.count(route_anchor)==js.count(class_anchor)==1,'upstream API/GUI anchor not unique')
 start=js.index(class_anchor);end=js.find('\nExt.define(',start+len(class_anchor));need(end>start,'node class boundary')
 part=js[start:end];need(part.count(anchor)==1 and 0<part.index(anchor)-part.index("itemId: 'jsconsole'")<2000,'exact node panel placement')
 imports='';routes='';panels='';new={}
 for product in products:
  if product=='manager':cls,package,title,ident,route,query,path='ZFSSnapshotViewer','pve-zfs-manager','ZFS Manager (Read-only)','zfsmanager-readonly','zfsmanager-ro','capacity',M
  else:cls,package,title,ident,route,query,path='ZFSReplicationManager','pve-zfs-replication-manager','ZFS Replication Manager (Read-only)','zfsrm-normal-readonly','zfs-replication','inventory',R
  imports+=f'\n# BEGIN BUMAVORY NORMAL {cls}\nuse PVE::API2::{cls};\n# END BUMAVORY NORMAL {cls}\n'
  routes+=f'# BEGIN BUMAVORY NORMAL {cls}\n__PACKAGE__->register_method({{\n    subclass => "PVE::API2::{cls}",\n    path => \'{route}\',\n}});\n# END BUMAVORY NORMAL {cls}\n\n'
  panels+=panel(title,ident,route,query)+'\n'
  new[path]=perl(cls,package,query,entry_hashes[product]).encode()
 new[N]=nodes.replace(import_anchor,import_anchor+imports,1).replace(route_anchor,routes+route_anchor,1).encode()
 new[P]=(js[:start]+part.replace(anchor,panels+'\n'+anchor,1)+js[end:]).encode()
 return new,dict(scope='explicit-readonly-fresh-insertion',pve_version=pve_version,products=products,scheduler_changes=False,entry_hashes=entry_hashes,files={k:{'before':PVE931_CLEAN.get(k),'after':sha(v)} for k,v in sorted(new.items())})
