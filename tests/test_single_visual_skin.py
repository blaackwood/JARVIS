from pathlib import Path
import ast
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SingleVisualSkinTests(unittest.TestCase):
    def test_startup_requires_the_new_visual_and_never_selects_an_old_skin(self):
        source = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("live_skin.attach(self._win)", source)
        self.assertIn("raise RuntimeError", source)
        self.assertNotIn("JARVIS_SKIN", source)
        self.assertNotIn("ui_skin", source)

    def test_live_skin_has_no_return_switch_or_classic_fallback(self):
        source = (ROOT / "visual_novo" / "live_skin.py").read_text(encoding="utf-8-sig")
        for token in ("_manual_classic", "_classic_needed", "_go_classic",
                      "_come_back", "start_classic", "_save_skin", "ui_skin"):
            with self.subTest(token=token):
                self.assertNotIn(token, source)
        tree = ast.parse(source)
        attach = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "attach")
        self.assertEqual([arg.arg for arg in attach.args.args], ["win"])

    def test_gui_is_a_real_runtime_package_not_a_path_to_an_old_visual_folder(self):
        init = (ROOT / "gui" / "__init__.py").read_text(encoding="utf-8")
        self.assertNotIn("__path__", init)
        self.assertTrue((ROOT / "gui" / "window.py").is_file())
        self.assertFalse((ROOT / "visual_classico").exists())
        self.assertFalse((ROOT / "gui_runtime").exists())

    def test_settings_route_does_not_fall_through_to_an_alternate_interface(self):
        source = (ROOT / "gui" / "window.py").read_text(encoding="utf-8")
        start = source.index("    def _route_holo_workspace")
        end = source.index("    def _open_customize", start)
        route = source[start:end]
        self.assertIn("return True", route)
        self.assertIn("skin.open_workspace(page)", route)
        self.assertNotIn("_manual_classic", route)

    def test_quiz_is_presented_by_the_new_skin(self):
        source = (ROOT / "gui" / "window.py").read_text(encoding="utf-8")
        self.assertIn("skin.show_quiz(topic, questions, grader)", source)
        skin = (ROOT / "visual_novo" / "live_skin.py").read_text(encoding="utf-8-sig")
        self.assertIn("def show_quiz(", skin)
        self.assertIn("def _sync_media_surface(", skin)

    def test_review_and_code_progress_route_to_new_selectable_content_surface(self):
        source = (ROOT / "gui" / "window.py").read_text(encoding="utf-8")
        skin = (ROOT / "visual_novo" / "live_skin.py").read_text(encoding="utf-8-sig")
        self.assertGreaterEqual(source.count("skin.show_rich_panel(title, \"\".join(parts))"), 2)
        self.assertIn("def show_rich_panel(self, title, html):", skin)
        self.assertIn('self.news_select.setHtml(rich_html)', skin)
        self.assertIn('self._panel_copy_text = self.news_select.toPlainText()', skin)

    def test_live_news_and_search_shortcuts_do_not_use_static_demo_content(self):
        skin = (ROOT / "visual_novo" / "live_skin.py").read_text(encoding="utf-8-sig")
        preview = (ROOT / "visual_novo" / "preview.py").read_text(encoding="utf-8-sig")
        self.assertIn("def open_news(self):", skin)
        self.assertIn("Busque e apresente as principais notícias atuais", skin)
        self.assertIn("def open_search(self):", skin)
        self.assertIn("Pesquise na web:", skin)
        self.assertIn("def open_news(self):", preview)  # prototype remains isolated in preview

    def test_active_visual_has_clean_portuguese_accents_and_labels(self):
        skin = (ROOT / "visual_novo" / "live_skin.py").read_text(encoding="utf-8-sig")
        preview = (ROOT / "visual_novo" / "preview.py").read_text(encoding="utf-8-sig")
        fragments = (
            "Voc" + chr(0x00ea) + ":",
            "Mem" + chr(0xf3) + "ria",
            "ativa" + chr(0xe7) + chr(0xe3) + "o",
            "not" + chr(0xed) + "cias",
            "PR" + chr(0xd3) + "XIMA",
        )
        for fragment in fragments:
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, skin)
        # Do not reject valid Portuguese uppercase accents such as Ã in
        # PERSONALIZAÇÃO. Reject common UTF-8/Windows-codepage mojibake sequences.
        for bad in ("Ãƒ", "Ã‚", "â€", chr(0xfffd)):
            with self.subTest(bad=bad):
                self.assertNotIn(bad, skin)
                self.assertNotIn(bad, preview)


    def test_iot_settings_are_reachable_from_the_active_holographic_settings_menu(self):
        skin = (ROOT / "visual_novo" / "live_skin.py").read_text(encoding="utf-8-sig")
        workspace = (ROOT / "gui" / "holo_workspace.py").read_text(encoding="utf-8")
        self.assertIn('op("iot", "Ecossistema IoT"', skin)
        self.assertIn('self.open_workspace("iot")', skin)
        self.assertIn('("iot", "IOT")', workspace)
        self.assertIn('if key == "iot":', workspace)
        self.assertIn('def _build_iot_panel(self, parent):', workspace)
        self.assertIn('self._iot_ha_discover_button.clicked.connect(self._iot_discover_home_assistant)', workspace)
        self.assertIn('client.list_supported_entities(limit=500)', workspace)
        self.assertIn('home_assistant_discovery_finished.connect(self._on_home_assistant_discovery_finished)', workspace)
        self.assertIn('def _on_home_assistant_discovery_finished(self, rows, error):', workspace)
        self.assertIn('self._iot_ha_area_discover.clicked.connect(self._iot_discover_home_assistant_areas)', workspace)
        self.assertIn('client.list_areas(limit=200)', workspace)
        self.assertIn('def _iot_show_home_assistant_area(self, *_args):', workspace)
        self.assertIn('home_assistant_area_entities_finished.connect(self._on_home_assistant_area_entities_finished)', workspace)
        self.assertIn('self._iot_ha_floor_discover.clicked.connect(self._iot_discover_home_assistant_floors)', workspace)
        self.assertIn('client.list_floors(limit=100)', workspace)
        self.assertIn('def _iot_show_home_assistant_floor(self, *_args):', workspace)
        self.assertIn('home_assistant_floor_entities_finished.connect(self._on_home_assistant_floor_entities_finished)', workspace)
        self.assertIn('self._iot_ha_health_button.clicked.connect(self._iot_check_home_assistant_health)', workspace)
        self.assertIn('check_iot_ecosystem_health(', workspace)
        self.assertIn('home_assistant_client=client', workspace)
        self.assertIn('MQTT BROKER & DEVICES', workspace)
        self.assertIn('retained snapshot (may be stale)', workspace)
        self.assertIn('live update received', workspace)
        self.assertIn('HOME ASSISTANT API & ENTITIES', workspace)
        self.assertIn('def _on_home_assistant_health_finished(self, report, error):', workspace)
        self.assertIn('self._iot_ha_health_watch_button.clicked.connect(self._iot_ha_toggle_health_watch)', workspace)
        self.assertIn('source="iot_ecosystem_health"', workspace)
        self.assertIn('RUN FULL IOT DIAGNOSTIC', workspace)
        self.assertIn('ENABLE UNIFIED IOT ALERTS', workspace)
        self.assertIn('def _iot_ha_toggle_health_watch(self):', workspace)
        self.assertIn('Unified MQTT and Home Assistant monitoring is enabled', workspace)
        self.assertIn('"iot_ecosystem_health"', workspace)
        self.assertIn('self._iot_ha_watch_add.clicked.connect(self._iot_ha_add_watch)', workspace)
        self.assertIn('def _iot_ha_add_watch(self):', workspace)
        self.assertIn('def _iot_ha_remove_watch(self):', workspace)
        self.assertIn('intelligence.runtime()', workspace)
        self.assertIn('self._iot_mqtt_discover_button.clicked.connect(self._iot_discover_mqtt_devices)', workspace)
        self.assertIn('def _iot_load_mqtt_candidate(self):', workspace)
        self.assertIn('def _on_iot_mqtt_discovery_finished(self, rows, error):', workspace)
        self.assertIn('self._iot_state_on = QLineEdit("ON")', workspace)
        self.assertIn('self._iot_state_off = QLineEdit("OFF")', workspace)
        self.assertIn('AVAILABILITY TOPIC (LWT)', workspace)
        self.assertIn('HEARTBEAT TOPIC (UNIX TIMESTAMP)', workspace)
        self.assertIn('heartbeat_timeout_seconds', workspace)
        self.assertIn('availability_delivery', workspace)
        self.assertIn('retained snapshot', workspace)
        self.assertIn('heartbeat_age_seconds', workspace)
        self.assertIn('self._iot_mqtt_watch_add.clicked.connect(self._iot_mqtt_add_watch)', workspace)
        self.assertIn('def _iot_mqtt_add_watch(self):', workspace)
        self.assertIn('def _iot_mqtt_remove_watch(self):', workspace)

    def test_windows_installer_bundles_the_runtime_visual_directory(self):
        script = (ROOT / "installer_build.ps1").read_text(encoding="utf-8")
        self.assertIn('--add-data "$P\\visual_novo;visual_novo"', script)
        self.assertIn('$RequiredVisualFiles = @("live_skin.py", "holo_ui.py", "preview.py")', script)
        self.assertIn('$BundledVisual = Join-Path $Out "visual_novo"', script)
        self.assertIn("The JARVIS holographic visual file was not included", script)

    def test_startup_diagnostics_use_the_platform_temp_directory(self):
        source = (ROOT / "gui" / "window.py").read_text(encoding="utf-8")
        self.assertIn("tempfile.gettempdir()", source)
        self.assertNotIn('open("/tmp/jarvis-', source)
        self.assertNotIn("open('/tmp/jarvis-", source)
        self.assertEqual(source.count("_append_startup_trace("), 5)

    def test_windows_pyinstaller_cache_is_reused_between_releases(self):
        script = (ROOT / "installer_build.ps1").read_text(encoding="utf-8")
        workflow = (ROOT / ".github" / "workflows" / "windows-installer.yml").read_text(encoding="utf-8")
        self.assertIn('foreach ($Path in @($D,$Out))', script)
        self.assertNotIn("PyInstaller --noconfirm --clean", script)
        self.assertIn("jarvis-source-mtimes.json", script)
        self.assertIn("LastWriteTimeUtc", script)
        self.assertIn("Get-FileHash", script)
        self.assertIn("            .venv", workflow)
        self.assertIn("            installer_build/work", workflow)
        self.assertIn("            installer_build/previous-package", workflow)
        self.assertIn("uses: actions/cache@v4", workflow)
        self.assertIn("jarvis-windows-build-", workflow)

    def test_windows_incremental_release_can_skip_full_setup(self):
        script = (ROOT / "installer_build.ps1").read_text(encoding="utf-8")
        workflow = (ROOT / ".github" / "workflows" / "windows-installer.yml").read_text(encoding="utf-8")
        self.assertIn('if ($env:JARVIS_SKIP_INSTALLER -eq "1")', script)
        self.assertIn("inputs.build_full_installer", workflow)
        self.assertIn("JARVIS_SKIP_INSTALLER", workflow)
        self.assertIn("github.event_name == 'push'", workflow)
        self.assertIn("Upload Windows delta-only package", workflow)
        self.assertIn("FULL_WINDOWS_INSTALLER", workflow)
        self.assertIn("Upload Windows full installer and delta", workflow)
        self.assertIn("installer_build/previous-package", workflow)
        self.assertIn("Using cached Windows package for base release", workflow)
        self.assertIn("No matching cached package", workflow)
        self.assertIn(".jarvis-package-version", workflow)

    def test_macos_installer_is_manual_only_until_release_preparation(self):
        workflow = (ROOT / ".github" / "workflows" / "macos-installer.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("  push:", workflow)
        self.assertNotIn("  pull_request:", workflow)

    def test_settings_exposes_a_manual_in_app_update_button(self):
        skin = (ROOT / "visual_novo" / "live_skin.py").read_text(encoding="utf-8-sig")
        workspace = (ROOT / "gui" / "holo_workspace.py").read_text(encoding="utf-8-sig")
        self.assertIn('op("updates", "Atualização do JARVIS"', skin)
        self.assertIn("lambda: w._check_for_updates(manual=True)", skin)
        self.assertIn('items[0]["lbl"] = self._tr("VERIFICAR")', skin)
        self.assertIn('QPushButton("UPDATE")', workspace)
        self.assertIn("self.win._check_for_updates(manual=True)", workspace)
        self.assertIn("nav.addWidget(self.update_button, 0)", workspace)

    def test_original_galaxy_stars_comets_and_task_orbits_remain_the_default_visual(self):
        holo = (ROOT / "visual_novo" / "holo_ui.py").read_text(encoding="utf-8-sig")
        galaxy = (ROOT / "visual_novo" / "galaxy_orb.py").read_text(encoding="utf-8-sig")
        self.assertIn('self.orb_style = "galaxia"', holo)
        self.assertIn("n = 3400", galaxy)
        self.assertIn("self._gx_orbs.append", galaxy)
        self.assertIn("def _gx_planets(", galaxy)
        self.assertIn("self._gx_planets(p, cam, cx, cy, zm, t, amp)", galaxy)

    def test_macos_full_zip_is_valid_when_no_compatible_delta_baseline_exists(self):
        workflow = (ROOT / ".github" / "workflows" / "windows-installer.yml").read_text(encoding="utf-8")
        self.assertIn("Skipping the optional delta", workflow)
        self.assertIn("WINDOWS_DELTA_COUNT", workflow)
        self.assertIn('test -s "release-assets/JARVIS-$VERSION-macOS-$arch.zip"', workflow)
        self.assertNotIn('test "$DELTA_COUNT" -eq 3', workflow)


if __name__ == "__main__":
    unittest.main()
