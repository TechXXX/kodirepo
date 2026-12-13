# -*- coding: utf-8 -*-
import tempfile

from a4kSubtitles.multicd import join_discs
from a4kSubtitles.selector_handoff import direct_playback_url
from a4kSubtitles.subtitle_positions import set_subtitles
subtitles_exts = ['.srt', '.sub']
subtitles_exts_secondary = ['.smi', '.ssa', '.aqt', '.jss', '.ass', '.rt']
subtitles_exts_all = subtitles_exts + subtitles_exts_secondary

def __download(core, filepath, request):
    request = dict(request)
    request['stream'] = True
    request.pop('a4k_action_args', None)
    response = core.request.execute(core, request)
    if response.status_code >= 400:
        raise Exception('Failed to download subtitle (HTTP: %s)' % response.status_code)

    with response as r:
        with open(filepath, 'wb') as f:
            r.raw.decode_content = True
            core.shutil.copyfileobj(r.raw, f)

def __extract_gzip(core, archivepath, filename):
    if not any(filename.lower().endswith(ext) for ext in subtitles_exts_all):
        # For now, we will use 'srt' to mark unknown file extensions as subtitles.
        filename = filename + ".srt"

    filepath = core.os.path.join(core.utils.temp_dir, filename)

    if core.utils.py2:
        with open(archivepath, 'rb') as f:
            gzip_file = f.read()

        with core.gzip.GzipFile(fileobj=core.utils.StringIO(gzip_file)) as gzip:
            with open(filepath, 'wb') as f:
                f.write(gzip.read())
                f.flush()
    else:
        with core.gzip.open(archivepath, 'rb') as f_in:
            with open(filepath, 'wb') as f_out:
                core.shutil.copyfileobj(f_in, f_out)

    return filepath

def __extract_zip(core, archivepath, filename, episodeid):
    sub_exts = subtitles_exts
    sub_exts_secondary = subtitles_exts_secondary

    try:
        using_libvfs = False
        with open(archivepath, 'rb') as f:
            zipfile = core.zipfile.ZipFile(core.BytesIO(f.read()))
        namelist = core.utils.get_zipfile_namelist(zipfile)
    except:
        using_libvfs = True
        archivepath_ = core.utils.quote_plus(archivepath)
        (dirs, files) = core.kodi.xbmcvfs.listdir('archive://%s' % archivepath_)
        namelist = [file.decode(core.utils.default_encoding) if core.utils.py2 else file for file in files]

    subfile = core.utils.find_file_in_archive(core, namelist, sub_exts + sub_exts_secondary, episodeid)

    if subfile:
        # Add the subtitle file extension.
        subfilename_and_ext = subfile.rsplit(".", 1)
        if len(subfilename_and_ext) > 1:
            filename = filename + "." + subfilename_and_ext[-1]

    dest = core.os.path.join(core.utils.temp_dir, filename)
    if not subfile:
        try:
            return __extract_gzip(core, archivepath, filename)
        except:
            try: core.os.remove(dest)
            except: pass
            try: core.os.rename(archivepath, dest)
            except: pass
            return dest

    if not using_libvfs:
        src = core.utils.extract_zipfile_member(zipfile, subfile, core.utils.temp_dir)
        try: core.os.remove(dest)
        except: pass
        try: core.os.rename(src, dest)
        except: pass
    else:
        src = 'archive://' + archivepath_ + '/' + subfile
        core.kodi.xbmcvfs.copy(src, dest)

    return dest

def __filename_lang_suffix_matches(core, name, lang_code):
    nameparts = name.rsplit(".", 1)
    if len(nameparts) <= 1:
        return False

    suffix = nameparts[1].lower()
    if suffix == lang_code.lower():
        return True

    return core.utils.get_lang_id(suffix, core.kodi.xbmc.ISO_639_2) == lang_code

def __insert_lang_code_in_filename(core, filename, lang_code, raw=False):
    name = core.utils.strip_non_ascii_and_unprintable(filename)
    nameparts = name.rsplit(".", 1)

    # Because this can be called via "raw" subtitles where sub ext exists we will ensure it ends with the subtitle ext.
    # Otherwise we will use "filename.lang_code" later the ext will be added on unzip process.
    if len(nameparts) > 1 and ("." + nameparts[1].lower() in subtitles_exts_all):
        if raw and __filename_lang_suffix_matches(core, nameparts[0], lang_code):
            return name
        return ".".join([nameparts[0], lang_code, nameparts[1]])

    if raw:
        if __filename_lang_suffix_matches(core, name, lang_code):
            return "{0}.srt".format(name)
        return "{0}.{1}.srt".format(name, lang_code)

    return "{0}.{1}".format(name, lang_code)

def __postprocess(core, filepath, lang_code):
    try:
        with open(filepath, 'rb') as f:
            text_bytes = f.read()

        if core.kodi.get_bool_setting('general.use_chardet'):
            encoding = ''
            if core.utils.py3:
                detection = core.utils.chardet.detect(text_bytes)
                detected_lang_code = core.utils.get_lang_id(detection['language'], core.kodi.xbmc.ISO_639_2)
                if detection['confidence'] == 1.0 or detected_lang_code == lang_code:
                    encoding = detection['encoding']

            if not encoding:
                encoding = core.utils.code_pages.get(lang_code, core.utils.default_encoding)

            text = text_bytes.decode(encoding)
        else:
            text = text_bytes.decode(core.utils.default_encoding)

        try:
            if all(ch in text for ch in core.utils.cp1251_garbled):
                text = text.encode(core.utils.base_encoding).decode('cp1251')
            elif all(ch in text for ch in core.utils.koi8r_garbled):
                try:
                    text = text.encode(core.utils.base_encoding).decode('koi8-r')
                except:
                    text = text.encode(core.utils.base_encoding).decode('koi8-u')
        except: pass

        try:
            clean_text = core.utils.cleanup_subtitles(core, text)
            if len(clean_text) > len(text) / 2:
                text = clean_text
        except: pass

        with open(filepath, 'wb') as f:
            f.write(text.encode(core.utils.default_encoding))
    except: pass

def __download_discs(core, args, filepath, lang_code):
    # Kodi scans temp_dir for attachable files. Keep all intermediate files
    # outside it, including when a download or timing check fails.
    service = core.services['opensubtitles']
    playback = direct_playback_url(core)
    with tempfile.TemporaryDirectory(dir=core.os.path.dirname(core.utils.temp_dir)) as work:
        path = core.os.path.join(work, 'part.srt')

        def read_part(file_id):
            if not file_id:
                raise ValueError('missing full-length timing reference')
            if playback and direct_playback_url(core) != playback:
                raise ValueError('playback changed')
            request = service.build_download_request(core, 'opensubtitles', {'url': file_id})
            __download(core, path, request)
            __postprocess(core, path, lang_code)
            with open(path, encoding='utf-8-sig') as handle:
                return handle.read()

        joined, shift, count = join_discs(
            read_part(args['url']), read_part(args['cd2_id']),
            lambda: read_part(args.get('timing_file_id')),
        )
        with open(path, 'w', encoding='utf-8') as output:
            output.write(joined)
        if playback and direct_playback_url(core) != playback:
            raise ValueError('playback changed')
        core.os.replace(path, filepath)
        core.logger.debug('OpenSubtitles joined CD1 and CD2 | cd2_shift_ms=%s | cues=%s' % (shift, count))


def __copy_sub_local(core, subfile):
    # Copy the subfile to local.
    if core.os.getenv('A4KSUBTITLES_TESTRUN') == 'true':
        return

    media_name = core.os.path.splitext(core.os.path.basename(core.kodi.xbmc.getInfoLabel('Player.Filename')))[0]
    sub_name, lang_code, extension = core.os.path.basename(subfile).rsplit(".", 2)
    file_dest, folder_dest = None, None
    if core.kodi.get_kodi_setting("subtitles.storagemode") == 0:
        folder_dest = core.kodi.xbmc.getInfoLabel('Player.Folderpath')
        file_dest = core.os.path.join(folder_dest, ".".join([media_name, lang_code, extension]))
    elif core.kodi.get_kodi_setting("subtitles.storagemode") == 1:
        folder_dest = core.kodi.get_kodi_setting("subtitles.custompath")
        file_dest = core.os.path.join(folder_dest, ".".join([media_name, lang_code, extension]))

    if file_dest and core.kodi.xbmcvfs.exists(folder_dest):
        core.kodi.xbmcvfs.copy(subfile, file_dest)

def download(core, params, preserve_existing=False):
    core.logger.debug(lambda: core.json.dumps(params, indent=2))

    # The suspend marker pauses the service while a subtitle is downloaded from
    # Kodi's subtitle search. Timing fallback candidates (preserve_existing) are
    # downloaded by the service itself: the marker made its loop reset the video
    # and reselect the first Dutch stream, undoing the confirmed replacement.
    if not preserve_existing:
        core.kodi.xbmcvfs.File(core.utils.suspend_service_file, 'w').close()
    # Timing-validated fallback candidates are downloaded beside the current
    # subtitle.  Do not delete the subtitle Kodi is actively rendering until a
    # replacement has passed the timing check.
    if not preserve_existing:
        core.shutil.rmtree(core.utils.temp_dir, ignore_errors=True)
    core.kodi.xbmcvfs.mkdirs(core.utils.temp_dir)

    try:
        actions_args = params['action_args']
        lang_code = core.utils.get_lang_id(actions_args['lang'], core.kodi.xbmc.ISO_639_2)
        # Kodi exposes the local filename in its stream selector.  Providers
        # can supply a shortened display filename alongside the complete
        # release name, so retain the latter whenever it is available.
        subtitle_release_name = actions_args.get('release_name') or actions_args['filename']
        filename = __insert_lang_code_in_filename(core, subtitle_release_name, lang_code, actions_args.get('raw', False))
        filename = core.utils.slugify_filename(filename)
        filename = filename.strip()
        if preserve_existing:
            # Distinct provider results can share a release name. Give every
            # fallback download its own path so it cannot overwrite the SRT
            # Kodi is currently rendering.
            identity = '%s|%s|%s' % (params.get('service_name', ''), actions_args.get('url', ''), filename)
            suffix = core.hashlib.sha1(identity.encode('utf-8')).hexdigest()[:10]
            root, extension = core.os.path.splitext(filename)
            filename = '%s.fallback.%s%s' % (root, suffix, extension)
        archivepath = core.os.path.join(core.utils.temp_dir, 'sub.zip')

        service_name = params['service_name']
        service = core.services[service_name]
        if service_name == 'opensubtitles' and actions_args.get('cd2_id'):
            filepath = core.os.path.join(core.utils.temp_dir, filename)
            try:
                __download_discs(core, actions_args, filepath, lang_code)
            except Exception as exc:
                # The usual runtime search can try another release. Never
                # publish only CD1 or log a signed download URL.
                core.logger.debug('OpenSubtitles two-CD join skipped | reason=%s' % (
                    str(exc) if type(exc) is ValueError else type(exc).__name__))
                return None
        else:
            request = service.build_download_request(core, service_name, actions_args)
            if actions_args.get('raw', False):
                filepath = core.os.path.join(core.utils.temp_dir, filename)
                __download(core, filepath, request)
            else:
                __download(core, archivepath, request)
                if actions_args.get('gzip', False):
                    filepath = __extract_gzip(core, archivepath, filename)
                else:
                    episodeid = actions_args.get('episodeid', '')
                    filepath = __extract_zip(core, archivepath, filename, episodeid)
            __postprocess(core, filepath, lang_code)

        is_ai_translated = bool(actions_args.get('ai_translated', False))
        is_machine_translated = bool(actions_args.get('machine_translated', False))
        if is_ai_translated or is_machine_translated:
            core.kodi.notification(core.kodi.translated_subtitle_notification_text(is_ai_translated, is_machine_translated), time=4000)

        if core.api_mode_enabled:
            __copy_sub_local(core, filepath)
            return filepath

        manual_subtitle = core.utils.persist_manual_subtitle(filepath)
        core.logger.debug('Setting manually selected subtitles: %s' % manual_subtitle)
        set_subtitles(core, manual_subtitle)
        listitem = core.kodi.xbmcgui.ListItem(label=manual_subtitle, offscreen=True)
        core.kodi.xbmcplugin.addDirectoryItem(
            handle=core.handle,
            url=manual_subtitle,
            listitem=listitem,
            isFolder=False,
        )
        core.kodi.xbmc.executebuiltin('Dialog.Close(SubtitleSearch)')
        return manual_subtitle
    finally:
        if not preserve_existing:
            core.kodi.xbmcvfs.delete(core.utils.suspend_service_file)
