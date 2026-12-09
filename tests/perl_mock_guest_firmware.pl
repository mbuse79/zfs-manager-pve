use strict; use warnings;
BEGIN {
 package PVE::RESTHandler; our %ROUTES;
 sub register_method {my($class,$def)=@_;$ROUTES{$def->{name}}=$def;}
 $INC{'PVE/RESTHandler.pm'}=1;
 package PVE::JSONSchema; sub get_standard_option {return {type=>'string'};}
 sub import {no strict 'refs';*{caller().'::get_standard_option'}=\&get_standard_option;}
 $INC{'PVE/JSONSchema.pm'}=1;
 package PVE::RPCEnvironment;
 sub get {return bless {},__PACKAGE__;} sub get_user{return 'root@pam';} sub check {return 1;}
 $INC{'PVE/RPCEnvironment.pm'}=1;
}
use JSON::PP qw(encode_json decode_json);
use Scalar::Util qw(tainted);
require 'PVE/API2/ZFSSnapshotViewer.pm';
my $rows=decode_json($ENV{ZFSM_FIRMWARE_ROWS});
my %by_ds=map {$_->{dataset}=>$_} @$rows;
my @writes;
my $expected_roles=decode_json($ENV{ZFSM_EXPECT_ROLES} || '["scsi0","scsi1","efidisk0","tpmstate0"]');
{
 no warnings 'redefine';
 local *PVE::API2::ZFSSnapshotViewer::_guest_lock=sub {1};
 local *PVE::API2::ZFSSnapshotViewer::_preview_secret=sub {'s'x64};
 local *PVE::API2::ZFSSnapshotViewer::_guest_access_rows=sub {$rows};
 local *PVE::API2::ZFSSnapshotViewer::_validate_test_guest=sub {$by_ds{$_[0]} or die 'Unknown guest disk'};
 local *PVE::API2::ZFSSnapshotViewer::_run_zfs_write=sub {die 'Snapshot writing is forbidden during exclusion'};
 local *PVE::API2::ZFSSnapshotViewer::_list_guest_snaps=sub {die 'Exclusion must not enumerate snapshots'};
 local *PVE::API2::ZFSSnapshotViewer::_run_capture=sub {
     my @args=@_;die 'tainted process argument' if grep {tainted($_)} @args;
     return '{"supported":false}' if $args[0] eq '/usr/bin/python3' && $args[1] eq '/usr/lib/pve-zfs-manager/zfsm_guest_rules.py';
     if ($args[0] eq '/usr/sbin/zfs' && $args[1] eq 'get') {
         my $value=$by_ds{$args[-1]}{drive}=~/^scsi/ ? 'false' : 'true';
         return join('',map {"$_\t$value\tlocal\n"} PVE::API2::ZFSSnapshotViewer::_autosnap_properties());
     }
     if ($args[0] eq '/usr/sbin/zfs' && $args[1] eq 'set') {push @writes,\@args;return '';}
     die 'Unexpected snapshot or scheduler command';
 };
 my $preview=$PVE::RESTHandler::ROUTES{'guest-autosnap-preview'}{code}->({node=>'fixture',guest=>'vm',vmid=>3000,excluded=>1});
 die 'Preview wrote or missed a drive' unless !@writes && @{$preview->{targets}}==@$expected_roles;
 my %roles=map {$_->{drive}=>1} @{$preview->{targets}};
 die 'Missing firmware role in preview' unless encode_json([sort keys %roles]) eq encode_json([sort @$expected_roles]);
 $PVE::RESTHandler::ROUTES{'guest-autosnap'}{code}->({node=>'fixture',guest=>'vm',vmid=>3000,excluded=>1,
     token=>$preview->{token},confirm=>'GUEST-AUTOSNAP:vm:3000',critical_ack=>1});
 die 'Wrong disk count' unless @writes==@$expected_roles;
 my %actual;
 for my $args (@writes) {
     die 'Missing interval' unless @$args==10;
     die 'Not exclusion-only' if grep {!/=false$/} @{$args}[2..8];
     die 'Touched another guest' unless $by_ds{$args->[-1]}{vmid}==3000;
     $actual{$by_ds{$args->[-1]}{drive}}=1;
 }
 die 'Firmware not excluded' unless encode_json([sort keys %actual]) eq encode_json([sort @$expected_roles]);
}
print "PASS: main, EFI and TPM disks excluded; no snapshot or schedule writes\n";
