#!/usr/bin/perl
# macOS bridge for an explicitly approved Colvia maintenance action.
use strict;
use warnings;
use Cwd qw(getcwd);
use Digest::SHA qw(sha256_hex);
use Encode qw(encode_utf8 decode_utf8);
use Fcntl qw(:DEFAULT :flock :mode F_GETFD F_SETFD FD_CLOEXEC);
use File::Basename qw(dirname basename);
use IO::Handle;
use JSON::PP ();

my $json = JSON::PP->new->utf8->canonical;
my $canonical = JSON::PP->new->utf8->canonical->pretty->indent_length(2)->space_before(0)->space_after(1);
my $uid = $<;
my $max_manifest = 4 * 1024 * 1024;
my $directory_flags = O_RDONLY | O_NOFOLLOW | O_NONBLOCK;

sub check {
    my ($condition, $code) = @_;
    die "$code\n" unless $condition;
}

sub digest_ok {
    return defined $_[0] && !ref($_[0]) && $_[0] =~ /\A[0-9a-f]{64}\z/;
}

sub simple_path {
    return defined $_[0] && !ref($_[0]) &&
        $_[0] =~ /\A[^:\\\x00-\x1f\x7f]+(?:\/[^:\\\x00-\x1f\x7f]+)*\z/ &&
        !grep { $_ eq '' || $_ eq '.' || $_ eq '..' || /[ .]\z/ } split m{/}, $_[0], -1;
}

sub stat_id {
    my ($state) = @_;
    return join ':', @{$state}[0, 1];
}

sub stamp {
    my ($state) = @_;
    return join ':', @{$state}[0, 1, 2, 3, 4, 5, 7, 9, 10];
}

sub open_dir {
    my ($path, $private) = @_;
    my @named = lstat $path;
    check(@named && S_ISDIR($named[2]), 'local-removal-directory-invalid');
    sysopen(my $file, $path, $directory_flags) or die "local-removal-directory-unavailable\n";
    my @opened = stat $file;
    check(@opened && stamp(\@opened) eq stamp(\@named) &&
          (!$private || ($opened[4] == $uid && ($opened[2] & 0077) == 0)),
          'local-removal-directory-changed');
    return $file;
}

sub plain_ancestors {
    my ($path) = @_;
    check(substr($path, 0, 1) eq '/', 'local-removal-directory-invalid');
    for (my $parent = $path; $parent ne '/'; $parent = dirname($parent)) {
        my @named = lstat $parent;
        check(@named && S_ISDIR($named[2]), 'local-removal-directory-invalid');
    }
}

sub open_file {
    my ($path, $limit) = @_;
    my @named = lstat $path;
    check(@named && S_ISREG($named[2]) && $named[3] == 1 && $named[4] == $uid &&
        ($named[2] & 0022) == 0 && $named[7] <= $limit, 'local-removal-file-invalid');
    sysopen(my $file, $path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        or die "local-removal-file-unavailable\n";
    binmode $file;
    my @opened = stat $file;
    check(@opened && stamp(\@opened) eq stamp(\@named), 'local-removal-file-changed');
    return ($file, \@opened);
}

sub still_named {
    my ($path, $file, $state) = @_;
    my @opened = stat $file;
    my @named = lstat $path;
    check(@opened && @named && stamp(\@opened) eq stamp($state) &&
          stamp(\@named) eq stamp($state), 'local-removal-file-changed');
}

sub read_small {
    my ($path, $limit) = @_;
    my ($file, $state) = open_file($path, $limit);
    my $bytes = '';
    my $n;
    do {
        $n = read($file, my $chunk, 8192);
        check(defined($n) && length($bytes)+$n <= $limit, 'local-removal-file-invalid');
        $bytes .= $chunk;
    } while ($n);
    check(length($bytes) == $state->[7], 'local-removal-file-changed');
    still_named($path, $file, $state);
    return ($bytes, $state);
}

sub object {
    my ($raw) = @_;
    my $value = eval { $json->decode($raw) };
    check(ref($value) eq 'HASH', 'local-removal-json-invalid');
    return $value;
}

sub manifest_tree {
    my ($runtime, $stage) = @_;
    my $inside = "$runtime/manifest.json";
    my ($raw, $state) = read_small($inside, $max_manifest);
    check(sha256_hex($raw) eq $stage->{manifest_sha256}, 'local-removal-manifest-changed');
    my $manifest = object($raw);
    check(($manifest->{version} // '') eq '1' && ($manifest->{os} // '') eq 'macos' &&
          ($manifest->{architecture} // '') eq 'arm64' &&
          ($manifest->{manager} // '') eq 'manager.py' &&
          ($manifest->{python} // '') eq $stage->{python} &&
          ref($manifest->{inventory}) eq 'ARRAY' && @{$manifest->{inventory}} <= 100000,
          'local-removal-manifest-invalid');
    my %files = ('manifest.json' => {size => length($raw), sha256 => $stage->{manifest_sha256}, mode => '100644'});
    my %dirs = ('' => 1);
    my %folded = ('manifest.json' => 1);
    my $total = 0;
    for my $row (@{$manifest->{inventory}}) {
        check(ref($row) eq 'HASH' && simple_path($row->{path}) && ($row->{kind} // '') eq 'regular' &&
              digest_ok($row->{sha256}) && ($row->{mode} // '') =~ /\A100(?:644|755)\z/ &&
              defined($row->{size}) && !ref($row->{size}) && $row->{size} =~ /\A[0-9]+\z/,
              'local-removal-manifest-invalid');
        my $path = encode_utf8($row->{path});
        check(!$folded{lc $row->{path}}++, 'local-removal-manifest-invalid');
        $total += $row->{size};
        check($total <= 4 * 1024 * 1024 * 1024, 'local-removal-manifest-invalid');
        $files{$path} = $row;
        for (my $part = dirname($path); $part ne '.'; $part = dirname($part)) {
            $dirs{$part} = 1;
        }
    }
    check($files{'manager.py'} && $files{'local-removal.json'} &&
          $files{'local-removal.json'}->{mode} eq '100644' && $files{'local-removal.json'}->{size} <= 4096 &&
          $files{encode_utf8($stage->{python})} &&
          $files{encode_utf8($stage->{python})}->{mode} eq '100755', 'local-removal-manifest-invalid');
    return (\%files, \%dirs);
}

# Walk from opened private directories. Changing a parent path cannot redirect
# a read or unlink to an unrelated directory. Compare verified stamps again
# before deleting a file, and never remove a directory that contains extra files.
sub walk_stage {
    my ($dir, $key, $files, $dirs, $remove, $seen) = @_;
    chdir $dir or die "local-removal-directory-changed\n";
    opendir(my $scan, '.') or die "local-removal-directory-unavailable\n";
    my @names = grep { $_ ne '.' && $_ ne '..' } readdir $scan;
    closedir $scan or die "local-removal-directory-unavailable\n";
    for my $name (@names) {
        my $relative = $key eq '' ? $name : "$key/$name";
        if (exists $dirs->{$relative}) {
            my $child = open_dir($name, 1);
            my @state = stat $child;
            if ($remove) {
                check($seen->{$relative} && $seen->{$relative} eq stat_id(\@state), 'local-removal-directory-changed');
            } else {
                $seen->{$relative} = stat_id(\@state);
            }
            walk_stage($child, $relative, $files, $dirs, $remove, $seen);
            chdir $dir or die "local-removal-directory-changed\n";
            if ($remove) {
                my @named = lstat $name;
                check(@named && stat_id(\@named) eq $seen->{$relative} && rmdir($name),
                      'local-removal-cleanup-unconfirmed');
            }
            next;
        }
        my $expected = $files->{$relative};
        check($expected, 'local-removal-stage-extra-file');
        my ($file, $state) = open_file($name, $expected->{size});
        check($state->[7] == $expected->{size} &&
              (($state->[2] & 0111) ? '100755' : '100644') eq $expected->{mode},
              'local-removal-stage-file-changed');
        if ($remove) {
            check($seen->{$relative} && $seen->{$relative} eq stamp($state), 'local-removal-stage-file-changed');
            still_named($name, $file, $state);
            unlink($name) or die "local-removal-cleanup-unconfirmed\n";
        } else {
            check(Digest::SHA->new(256)->addfile($file)->hexdigest eq $expected->{sha256},
                  'local-removal-stage-file-changed');
            still_named($name, $file, $state);
            $seen->{$relative} = stamp($state);
        }
    }
}

sub stage_identity {
    my ($parent, $stage) = @_;
    chdir $parent or die "local-removal-directory-changed\n";
    my $dir = open_dir($stage->{name}, 1);
    my @opened = stat $dir;
    check(ref($stage->{stage_identity}) eq 'ARRAY' && @{$stage->{stage_identity}} == 3 &&
          !(grep { !defined($_) || ref($_) || $_ !~ /\A[0-9]+\z/ } @{$stage->{stage_identity}}),
          'local-removal-stage-binding-invalid');
    local $ENV{LC_ALL} = 'C';
    open(my $info, '-|', '/usr/bin/stat', '-f', '%d:%i:%.9FB', $stage->{name})
        or die "local-removal-directory-unavailable\n";
    my $native = <$info>;
    check(close($info) && defined($native) && $native =~ /\A([0-9]+):([0-9]+):([0-9]+)\.([0-9]{9})\n\z/,
          'local-removal-stage-binding-invalid');
    my ($dev, $ino, $seconds, $nanos) = ($1, $2, $3, $4);
    my ($want_dev, $want_ino, $want_birth) = @{$stage->{stage_identity}};
    # The Python port may derive birth ns from a double-precision timestamp.
    check($dev == $opened[0] && $ino == $opened[1] && $want_dev == $dev && $want_ino == $ino &&
          abs(($seconds * 1_000_000_000 + $nanos) - $want_birth) <= 512,
          'local-removal-stage-binding-invalid');
    check(!exists($stage->{identity}) || stat_id(\@opened) eq $stage->{identity},
          'local-removal-directory-changed');
    return ($dir, stat_id(\@opened));
}

sub verify_context {
    my ($stage, $file, $expected_stamp) = @_;
    my ($raw, $state) = read_small('local-removal.json', 4096);
    check(stamp($state) eq $expected_stamp && sha256_hex($raw) eq $file->{sha256},
          'local-removal-context-changed');
    # The record is a regular member of the verified manifest and repeats
    # the exact removal scope from the directly captured prepare response.
    my $expected = {
        version => 1,
        root => $stage->{root_digest},
        identity => $stage->{home_identity},
        selected => {slot => $stage->{slot}, manifest_sha256 => $stage->{source_manifest_sha256}},
        action => $stage->{action},
        operation => $stage->{operation},
        stage => $stage->{name},
    };
    check($raw eq $canonical->encode($expected), 'local-removal-context-mismatch');
}

sub verified_stage {
    my ($parent, $stage) = @_;
    my ($dir, $identity) = stage_identity($parent, $stage);
    chdir $dir or die "local-removal-directory-changed\n";
    opendir(my $scan, '.') or die "local-removal-directory-unavailable\n";
    my @names = grep { $_ ne '.' && $_ ne '..' } readdir $scan;
    closedir $scan or die "local-removal-directory-unavailable\n";
    check(@names == 1 && $names[0] eq 'runtime', 'local-removal-stage-extra-file');
    my $runtime = open_dir('runtime', 1);
    my @state = stat $runtime;
    my ($files, $dirs) = manifest_tree('runtime', $stage);
    my %seen;
    walk_stage($runtime, '', $files, $dirs, 0, \%seen);
    check(keys(%seen) == keys(%$files)+keys(%$dirs)-1, 'local-removal-stage-incomplete');
    chdir $runtime or die "local-removal-directory-changed\n";
    verify_context($stage, $files->{'local-removal.json'}, $seen{'local-removal.json'});
    chdir $dir or die "local-removal-directory-changed\n";
    my @named = lstat 'runtime';
    check(@named && stat_id(\@state) eq stat_id(\@named), 'local-removal-directory-changed');
    $seen{''} = stat_id(\@state);
    return (\%seen, $identity, $files, $dirs);
}

sub cleanup_stage {
    my ($parent, $stage, $before) = @_;
    my ($after, undef, $files, $dirs) = verified_stage($parent, $stage);
    check($json->encode($before) eq $json->encode($after), 'local-removal-stage-changed');
    my ($dir) = stage_identity($parent, $stage);
    chdir $dir or die "local-removal-directory-changed\n";
    my $runtime = open_dir('runtime', 1);
    my @runtime = stat $runtime;
    check(stat_id(\@runtime) eq $before->{''}, 'local-removal-directory-changed');
    walk_stage($runtime, '', $files, $dirs, 1, $before);
    chdir $dir or die "local-removal-directory-changed\n";
    my @named = lstat 'runtime';
    check(@named && stat_id(\@named) eq $before->{''} && rmdir('runtime'),
          'local-removal-cleanup-unconfirmed');
    chdir $parent or die "local-removal-directory-changed\n";
    @named = lstat $stage->{name};
    check(@named && stat_id(\@named) eq $stage->{identity} && rmdir($stage->{name}),
          'local-removal-cleanup-unconfirmed');
}

sub stage_packet {
    my ($raw, $root, $action, $operation) = @_;
    my $reply = object($raw);
    my $binding = delete $reply->{binding_sha256};
    check(digest_ok($binding) && sha256_hex($canonical->encode($reply)) eq $binding,
          'local-removal-stage-binding-invalid');
    my $prefix = decode_utf8(dirname($root).'/');
    my $space = $reply->{stage} // '';
    my ($name) = $space =~ /\A\Q$prefix\E(Colvia-local-[a-f0-9]{32})\z/;
    check(($reply->{version} // '') eq '1' && ($reply->{os} // '') eq 'macos' &&
          ($reply->{architecture} // '') eq 'arm64' && ($reply->{action} // '') eq $action &&
          ($reply->{operation} // '') eq $operation && ($reply->{manager} // '') eq 'manager.py' &&
          defined($name) && digest_ok($reply->{manifest_sha256}) &&
          ($reply->{python} // '') eq 'runtime/bin/python3.14' &&
          defined($reply->{slot}) && $reply->{slot} =~ /\A[A-Za-z0-9][A-Za-z0-9._-]{0,159}\z/ &&
          digest_ok($reply->{source_manifest_sha256}) && ref($reply->{home_identity}) eq 'ARRAY' &&
          @{$reply->{home_identity}} == 2 &&
          !(grep { !defined($_) || ref($_) || $_ !~ /\A[0-9]+\z/ } @{$reply->{home_identity}}),
          'local-removal-prepare-result-invalid');
    # Keep native path bytes when joining with a possibly non-ASCII account path.
    return {%$reply, name => encode_utf8($name), root_digest => sha256_hex($root)};
}

sub check_installation {
    my ($root, $stage, $resume) = @_;
    # Purge can already have retired the original home. Its external journal
    # subsequently binds the operation, including when a new home exists.
    if ($resume && $stage->{action} eq 'purge') {
        my @named = lstat $root;
        return if !@named && $!{ENOENT};
    }
    my $home = open_dir($root, 1);
    my @opened = stat $home;
    check(stat_id(\@opened) eq join(':', @{$stage->{home_identity}}), 'local-removal-home-changed');
    return if $resume;
    open_dir("$root/runtime", 1);
    my ($raw) = read_small("$root/runtime/runtime.json", 16384);
    my $selected = object($raw)->{selected};
    check(ref($selected) eq 'HASH' && ($selected->{slot} // '') eq $stage->{slot} &&
          ($selected->{manifest_sha256} // '') eq $stage->{source_manifest_sha256},
          'local-removal-source-changed');
}

sub authenticated_manager {
    my ($root) = @_;
    plain_ancestors("$root/bin");
    open_dir($root, 1);
    open_dir("$root/bin", 1);
    my ($data) = read_small("$root/entry.json", 16384);
    my $entry = object($data);
    check(($entry->{version} // '') eq '1' && ($entry->{os} // '') eq 'macos' &&
          ($entry->{architecture} // '') eq 'arm64' && digest_ok($entry->{sha256}),
          'local-removal-entry-invalid');
    my $path = "$root/bin/colvia-manage";
    my ($file, $state) = open_file($path, 64*1024*1024);
    check($state->[2] & 0111 && Digest::SHA->new(256)->addfile($file)->hexdigest eq $entry->{sha256},
          'local-removal-entry-changed');
    still_named($path, $file, $state);
    return $path;
}

sub prepare {
    my ($root, $action, $operation) = @_;
    my $entry = authenticated_manager($root);
    open(my $child, '-|', $entry, '--json', 'prepare-local-removal', '--operation', $operation,
         '--action', $action) or die "local-removal-prepare-unavailable\n";
    binmode($child);
    my $raw = '';
    while (my $n = read($child, my $chunk, 4096)) {
        check(length($raw)+$n <= 16384, 'local-removal-prepare-result-invalid');
        $raw .= $chunk;
    }
    unless (close $child) {
        print STDERR $raw if length($raw);
        die "local-removal-prepare-unavailable\n";
    }
    return $raw;
}

sub hold_record {
    my ($file) = @_;
    flock($file, LOCK_EX | LOCK_NB) or die "local-removal-stage-busy\n";
    my $flags = fcntl($file, F_GETFD, 0);
    # The detached maintenance child keeps this outside lock if our runner dies.
    check(defined($flags) && fcntl($file, F_SETFD, $flags & ~FD_CLOEXEC),
          'local-removal-stage-lock-unavailable');
}

sub write_resume {
    my ($record, $state, $parent) = @_;
    my $bytes = $json->encode($state);
    sysopen(my $file, $record, O_CREAT | O_EXCL | O_RDWR | O_NOFOLLOW, 0600)
        or die "local-removal-resume-record-unavailable\n";
    hold_record($file);
    check(print({$file} $bytes), 'local-removal-resume-record-unavailable');
    check($file->flush && $file->sync && $parent->sync, 'local-removal-resume-record-unavailable');
    return ($file, sha256_hex($bytes));
}

sub read_resume {
    my ($record, $proof) = @_;
    my ($file, $state) = open_file($record, 16384);
    check(($state->[2] & 0077) == 0, 'local-removal-resume-record-invalid');
    hold_record($file);
    my $raw = '';
    my $n = read($file, $raw, 16385);
    check(defined($n) && $n == $state->[7] && sha256_hex($raw) eq $proof,
          'local-removal-resume-proof-mismatch');
    still_named($record, $file, $state);
    return (object($raw), $file);
}

sub remove_record {
    my ($file, $record, $parent) = @_;
    my @opened = stat $file;
    my @named = lstat $record;
    check(@opened && @named && stamp(\@opened) eq stamp(\@named) && unlink($record) && $parent->sync,
          'local-removal-resume-record-changed');
}

sub run {
    my ($user_home, @args) = @_;
    my $root = "$user_home/Library/Application Support/Colvia";
    my $parent_path = dirname($root);
    plain_ancestors($parent_path);
    my $parent = open_dir($parent_path, 0);
    my @parent_info = stat $parent;
    check($uid != 0 && $> == $uid && $parent_info[4] == $uid && ($parent_info[2] & 0022) == 0,
          'local-removal-account-invalid');
    my ($flag, $operation, @rest) = @args;
    check(defined($flag) && defined($operation) && $operation =~ /\A[A-Za-z0-9][A-Za-z0-9._-]{0,109}\z/,
          'local-removal-arguments-invalid');
    check($flag =~ /\A--(purge-preview|purge|uninstall-preview|uninstall|resume-purge|resume-uninstall)\z/,
          'local-removal-arguments-invalid');
    my $action = $1;
    check($action !~ /purge/ || $operation =~ /\A[a-z0-9][a-z0-9-]{0,63}\z/, 'local-removal-arguments-invalid');
    my $preview = $action =~ /-preview\z/;
    my $resume = $action =~ /\Aresume-/;
    my $receipt = $preview ? undef : shift @rest;
    check($preview || digest_ok($receipt), 'local-removal-arguments-invalid');
    my $exclude = !$resume && $action =~ /\Apurge/ && @rest == 1 && $rest[0] eq '--exclude-unavailable';
    shift @rest if $exclude;
    check($resume || !@rest, 'local-removal-arguments-invalid');

    # Neither the launcher nor the detached worker inherits project paths,
    # interpreter overrides, provider secrets, or a caller-supplied HOME.
    local %ENV = (HOME => $user_home, PATH => '/usr/bin:/bin', LANG => 'en_US.UTF-8');
    chdir $parent or die "local-removal-directory-changed\n";
    if ($preview) {
        my $entry = authenticated_manager($root);
        my @preview_args = ('--json', 'preview-local-removal', '--action', $action, '--operation', $operation);
        push @preview_args, '--exclude-unavailable' if $exclude;
        exec { $entry } $entry, @preview_args or die "local-removal-preview-unavailable\n";
    }
    my ($state, $guard, $record, $proof);
    if ($resume) {
        check(@rest == 4 && $rest[0] eq '--local-stage' && $rest[1] =~ /\AColvia-local-[a-f0-9]{32}\z/ &&
              $rest[2] eq '--local-proof' && digest_ok($rest[3]), 'local-removal-resume-proof-required');
        $record = "$parent_path/$rest[1].resume.json";
        $proof = $rest[3];
        ($state, $guard) = read_resume($record, $proof);
        check(($state->{root} // '') eq decode_utf8($root) && ($state->{operation} // '') eq $operation &&
              ($state->{action} // '') eq substr($action, 7) && ($state->{receipt} // '') eq $receipt &&
              defined($state->{preparation}) && !ref($state->{preparation}) &&
              ($state->{stage_stamp} // '') =~ /\A[0-9]+:[0-9]+\z/,
              'local-removal-resume-proof-mismatch');
    } else {
        my $raw = prepare($root, $action, $operation);
        $state = {root => decode_utf8($root), action => $action, operation => $operation,
                  preparation => decode_utf8($raw)};
    }
    my $stage = stage_packet(encode_utf8($state->{preparation}), $root, $state->{action}, $operation);
    if ($resume) {
        check($stage->{name} eq $rest[1], 'local-removal-resume-proof-mismatch');
        $stage->{identity} = $state->{stage_stamp};
    }
    check_installation($root, $stage, $resume);
    my ($verified, $identity) = verified_stage($parent, $stage);
    $stage->{identity} = $identity;
    chdir $parent or die "local-removal-directory-changed\n";
    if (!$resume) {
        $state->{receipt} = $receipt;
        $state->{stage_stamp} = $identity;
        $record = "$parent_path/$stage->{name}.resume.json";
        ($guard, $proof) = write_resume($record, $state, $parent);
    }
    print STDERR "Local removal recovery: --resume-$state->{action} $operation RECEIPT ",
        "--local-stage $stage->{name} --local-proof $proof\n";
    my $runtime = "$parent_path/$stage->{name}/runtime";
    my $verb = $resume ? "bootstrap-$state->{action}-resume" : "bootstrap-$action";
    my @worker = ("$runtime/".encode_utf8($stage->{python}), '-I', '-B', "$runtime/manager.py", $verb,
                  '--management-root', $root, '--bootstrap-stage', $runtime,
                  '--bootstrap-manifest-sha256', $stage->{manifest_sha256}, '--operation', $operation);
    push @worker, ('--receipt', $receipt);
    push @worker, '--exclude-unavailable' if $exclude;
    my $status = system { $worker[0] } @worker;
    if ($status == 0) {
        my $done = eval {
            cleanup_stage($parent, $stage, $verified);
            remove_record($guard, $record, $parent) if $guard;
            1;
        };
        unless ($done) {
            print STDERR "Check the remaining removal preparation: $parent_path/$stage->{name}\n";
            return 4 if $status == 0;
        }
    }
    return 2 if $status == -1;
    return ($status & 127) ? 128 + ($status & 127) : $status >> 8;
}

unless (caller) {
    umask 077;
    my ($home) = (getpwuid($uid))[7];
    my $result = eval { run($home, @ARGV) };
    if ($@) {
        print STDERR $@;
        exit 2;
    }
    exit $result;
}
1;
