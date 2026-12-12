use strict;
use warnings;
BEGIN {
    package PVE::RESTHandler;
    our %ROUTES;
    sub register_method {my ($c,$d)=@_;$ROUTES{$d->{name}}=$d;}
    $INC{'PVE/RESTHandler.pm'}=1;
    package PVE::JSONSchema;
    sub get_standard_option {return {type=>'string'};}
    sub import {no strict 'refs';*{caller().'::get_standard_option'}=\&get_standard_option;}
    $INC{'PVE/JSONSchema.pm'}=1;
    package PVE::RPCEnvironment;
    our $USER='root@pam';
    sub get {return bless {},__PACKAGE__;}
    sub get_user {return $USER;}
    sub fork_worker {my ($self,$type,$node,$user,$code)=@_;$code->();return 'fixture-upid';}
    $INC{'PVE/RPCEnvironment.pm'}=1;
    package PVE::Tools;
    our @CALLS;
    sub run_command {
        my ($args,%opts)=@_;push @CALLS,[@$args];
        die 'Unfixed service executable' unless $args->[0] eq '/usr/bin/systemd-run';
        die 'Unexpected interpreter' unless $args->[6] eq '/usr/bin/python3';
        die 'Unexpected runtime entry' unless $args->[7] eq '/usr/lib/pve-zfs-manager/zfsm_control_cli.py';
        die 'Environment leaked' if exists($ENV{PYTHONPATH}) || exists($ENV{PERL5LIB});
        # Execute argument serialization under real -T, independently of systemd.
        my @payload=@$args[8..$#$args];
        open(my $fh,'-|','/usr/bin/python3','-c','import json,sys; print(json.dumps(sys.argv[1:]))',@payload) or die $!;
        local $/;my $out=<$fh>;close($fh) or die 'Tainted payload rejected';
        print $out;
    }
}
require 'PVE/API2/ZFSSnapshotViewer.pm';
my %routes=%PVE::RESTHandler::ROUTES;
{
    no warnings 'redefine';
    local *PVE::API2::ZFSSnapshotViewer::_admin_identity=sub {return $PVE::RPCEnvironment::USER;};
    local *PVE::API2::ZFSSnapshotViewer::_cluster_json=sub {return {status=>undef};};
    for my $key(qw(control_status control_action)) {
        my $r=$routes{$key};die 'Unprotected route' unless $r->{protected} && $r->{proxyto} eq 'node';
        for my $user('operator@pve','root@pam!token') {
            $PVE::RPCEnvironment::USER=$user;
            die 'Non-root/token accepted' if eval{$r->{code}->({node=>'fixture',operation=>'align',confirm=>1});1};
        }
    }
    $PVE::RPCEnvironment::USER='root@pam';
    for my $p(
      {node=>'fixture',operation=>'align'},
      {node=>'fixture',operation=>'align;id',confirm=>1},
      {node=>'fixture',operation=>'stage',payload=>'{"archive":"/etc/passwd"}',confirm=>1},
      {node=>'fixture',operation=>'rule-save',payload=>'{"keep":[]}',confirm=>1},
      {node=>'fixture',operation=>'align',payload=>'{"shell":"id"}',confirm=>1}
    ) {die 'Unsafe/unconfirmed control accepted' if eval{$routes{control_action}{code}->($p);1};}
    die 'Unsafe request started a task' if @PVE::Tools::CALLS;
    my $op=$ENV{ZFSM_CONTROL_TEST_OP};my $payload=$ENV{ZFSM_CONTROL_TEST_PAYLOAD};
    my $out=$routes{control_action}{code}->({node=>$ENV{ZFSM_CONTROL_TEST_NODE},operation=>$op,payload=>$payload,confirm=>1});
    die 'Confirmed request missing' unless $out eq 'fixture-upid' && @PVE::Tools::CALLS==1;
}
print "PASS: root-only control authorization, confirmation, fixed argv and real taint execution\n";
