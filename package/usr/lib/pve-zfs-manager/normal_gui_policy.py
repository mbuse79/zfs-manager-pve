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
def perl(cls,product,query):
 return f"""package PVE::API2::{cls};
use strict; use warnings;
use base qw(PVE::RESTHandler);
use PVE::JSONSchema qw(get_standard_option);
use PVE::Tools qw(run_command);
use JSON::PP qw(decode_json);
# Explicit read-only conversion; no legacy writes, no scheduler or service actions.
sub report {{
  my ($query)=@_;
  die "Invalid fixed read-only command" unless $query eq '{query}' || $query eq 'source-offer';
  my $path='/usr/lib/{product}/readonly_preview.py';
  my @s=lstat($path);
  die "Untrusted read-only entrypoint" unless @s && -f _ && ! -l _ && $s[4] == 0 && !($s[2] & 0022);
  my $body='';
  local %ENV=(PATH=>'/usr/bin:/usr/sbin',LC_ALL=>'C');
  run_command(['/usr/bin/python3','-IB',$path,$query],timeout=>30,
       outfunc=>sub {{ $body .= $_[0]."\\n"; die "Bounded report exceeded" if length($body)>8_000_000; }});
  my $r=decode_json($body);
  die "Unexpected report" unless ref($r) eq 'HASH' && ($r->{{product}}//'') eq '{product}';
  die "Mutation report forbidden" if $query ne 'source-offer' && (!exists $r->{{actions_performed}} || $r->{{actions_performed}});
  return $r;
}}
__PACKAGE__->register_method({{name=>'normal_readonly_report',path=>'{query}',method=>'GET',protected=>1,proxyto=>'node',
 permissions=>{{check=>['perm','/nodes/{{node}}',['Sys.Audit']]}},
 description=>'Read-only local ZFS report; no activation.',
 parameters=>{{additionalProperties=>0,properties=>{{node=>get_standard_option('pve-node')}}}},
 returns=>{{type=>'object',additionalProperties=>1}},code=>sub {{ return report('{query}'); }} }});
__PACKAGE__->register_method({{name=>'source_offer',path=>'source-offer',method=>'GET',protected=>1,proxyto=>'node',
 permissions=>{{check=>['perm','/nodes/{{node}}',['Sys.Audit']]}},
 description=>'Corresponding source information only.',
 parameters=>{{additionalProperties=>0,properties=>{{node=>get_standard_option('pve-node')}}}},
 returns=>{{type=>'object',additionalProperties=>1}},code=>sub {{ return report('source-offer'); }} }});
1;
"""
def panel(title,id,route,query):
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
