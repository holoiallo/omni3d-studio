/* Omni3D Studio — Headless Adobe After Effects ExtendScript Bridge (ES3-compatible).
 *
 * Driven out-of-process by `o3d.engines.runners.run_after_effects_job(...)` via:
 *   AfterFX.exe -noui -r <this_script.jsx>
 *
 * Contract:
 *   - Reads JSON job specification path from env var `O3D_AE_JOB_JSON`.
 *   - Supports operations (`job.op`):
 *       1. "probe"              : Report AE version, installed optical/glow plugins, and bitsPerChannel support.
 *       2. "assemble_finishing" : Build a 32-bit float .aep comp from image sequence/video + audio + optional
 *                                 Glow/Deep Glow, Lumetri/Curves grade, vignette, grain, and HUD/Title layers,
 *                                 queue an output render item, and save the .aep for `aerender`.
 *       3. "run_script"         : Execute an Agent-authored `.jsx` script via $.evalFile with O3D_PARAMS injected.
 *   - Always writes a structured JSON receipt to `job.receipt_path` before closing cleanly.
 */

(function () {
    // -------------------------------------------------------------------------
    // ES3-Safe Minimal JSON Serializer & File Helpers (works on all AE CC versions)
    // -------------------------------------------------------------------------
    function _escStr(s) {
        return String(s)
            .replace(/\\/g, "\\\\")
            .replace(/"/g, '\\"')
            .replace(/\r/g, "\\r")
            .replace(/\n/g, "\\n")
            .replace(/\t/g, "\\t");
    }

    function _jsonStringify(val) {
        if (val === null || val === undefined) {
            return "null";
        }
        var t = typeof val;
        if (t === "boolean") {
            return val ? "true" : "false";
        }
        if (t === "number") {
            return isFinite(val) ? String(val) : "null";
        }
        if (t === "string") {
            return '"' + _escStr(val) + '"';
        }
        if (val instanceof Array) {
            var arrOut = [];
            for (var i = 0; i < val.length; i++) {
                arrOut.push(_jsonStringify(val[i]));
            }
            return "[" + arrOut.join(",") + "]";
        }
        var objOut = [];
        for (var k in val) {
            if (val.hasOwnProperty(k) && typeof val[k] !== "function" && val[k] !== undefined) {
                objOut.push('"' + _escStr(k) + '":' + _jsonStringify(val[k]));
            }
        }
        return "{" + objOut.join(",") + "}";
    }

    function _jsonParse(raw) {
        // Safe for trusted local O3D job files created by Python in a temp dir.
        return eval("(" + raw + ")");
    }

    function _readText(pathStr) {
        var f = new File(pathStr);
        if (!f.exists) {
            throw new Error("File not found: " + pathStr);
        }
        f.encoding = "UTF-8";
        if (!f.open("r")) {
            throw new Error("Cannot open file for reading: " + pathStr);
        }
        var txt = f.read();
        f.close();
        return txt;
    }

    function _writeText(pathStr, content) {
        var f = new File(pathStr);
        if (f.parent && !f.parent.exists) {
            f.parent.create();
        }
        f.encoding = "UTF-8";
        if (!f.open("w")) {
            throw new Error("Cannot open file for writing: " + pathStr);
        }
        f.write(content);
        f.close();
    }

    function _hasEffect(matchName) {
        try {
            var fxList = app.effects;
            for (var i = 0; i < fxList.length; i++) {
                if (fxList[i].matchName === matchName) {
                    return true;
                }
            }
        } catch (e) {}
        return false;
    }

    function _detectNotableEffects() {
        var probes = [
            "ADBE Glo2",
            "ADBE Lumetri",
            "ADBE CurvesCustom",
            "ADBE Camera Lens Blur",
            "ADBE Add Grain",
            "ADBE Noise2",
            "ADBE Fast Blur",
            "ADBE Gaussian Blur 2",
            "VIDEOCOPILOT OpticalFlares",
            "PE Deep Glow",
            "RG Magic Bullet Looks"
        ];
        var found = [];
        for (var i = 0; i < probes.length; i++) {
            if (_hasEffect(probes[i])) {
                found.push(probes[i]);
            }
        }
        return found;
    }

    function _isImageSequencePath(p) {
        var low = String(p || "").toLowerCase();
        return /\.(exr|png|tif|tiff|dpx|jpg|jpeg)$/.test(low);
    }

    function _importFootage(filePath, isSequence, fps) {
        var f = new File(filePath);
        if (!f.exists) {
            throw new Error("Footage file not found: " + filePath);
        }
        var opts = new ImportOptions(f);
        if (isSequence) {
            opts.sequence = true;
            opts.forceAlphabetical = false;
        }
        var item = app.project.importFile(opts);
        if (isSequence && fps && item.mainSource) {
            try {
                item.mainSource.conformFrameRate = Number(fps);
            } catch (e) {}
        }
        return item;
    }

    function _addHudReticleLayer(comp, hudText, duration) {
        var shapeLayer = comp.layers.addShape();
        shapeLayer.name = "O3D_HUD_Reticle";
        shapeLayer.startTime = 0;
        shapeLayer.outPoint = duration;
        var w = comp.width;
        var h = comp.height;
        var padX = Math.round(w * 0.045);
        var padY = Math.round(h * 0.06);
        var arm = Math.round(Math.min(w, h) * 0.04);

        var corners = [
            [[-w / 2 + padX, -h / 2 + padY + arm], [-w / 2 + padX, -h / 2 + padY], [-w / 2 + padX + arm, -h / 2 + padY]],
            [[w / 2 - padX - arm, -h / 2 + padY], [w / 2 - padX, -h / 2 + padY], [w / 2 - padX, -h / 2 + padY + arm]],
            [[-w / 2 + padX, h / 2 - padY - arm], [-w / 2 + padX, h / 2 - padY], [-w / 2 + padX + arm, h / 2 - padY]],
            [[w / 2 - padX - arm, h / 2 - padY], [w / 2 - padX, h / 2 - padY], [w / 2 - padX, h / 2 - padY - arm]]
        ];

        var contents = shapeLayer.property("ADBE Root Vectors Group");
        for (var i = 0; i < corners.length; i++) {
            var grp = contents.addProperty("ADBE Vector Group");
            grp.name = "Corner_" + (i + 1);
            var vecs = grp.property("ADBE Vectors Group");
            var pathProp = vecs.addProperty("ADBE Vector Shape - Group").property("ADBE Vector Shape");
            var sh = new Shape();
            sh.vertices = corners[i];
            sh.closed = false;
            pathProp.setValue(sh);
            var stroke = vecs.addProperty("ADBE Vector Graphic - Stroke");
            stroke.property("ADBE Vector Stroke Color").setValue([0.65, 0.92, 1.0, 1.0]);
            stroke.property("ADBE Vector Stroke Width").setValue(2.0);
        }
        shapeLayer.property("ADBE Transform Group").property("ADBE Opacity").setValue(68);

        if (hudText && String(hudText).length > 0) {
            var txtLayer = comp.layers.addText(String(hudText));
            txtLayer.name = "O3D_HUD_Telemetry";
            var tdProp = txtLayer.property("ADBE Text Properties").property("ADBE Text Document");
            var td = tdProp.value;
            td.fontSize = Math.max(16, Math.round(h * 0.022));
            td.fillColor = [0.75, 0.95, 1.0];
            td.justification = ParagraphJustification.LEFT_JUSTIFY;
            tdProp.setValue(td);
            txtLayer.property("ADBE Transform Group").property("ADBE Position").setValue([padX + 12, padY + td.fontSize + 10]);
            txtLayer.property("ADBE Transform Group").property("ADBE Opacity").setValue(78);
        }
    }

    function _addTitleLayer(comp, titleText, subtitleText, duration) {
        var txtLayer = comp.layers.addText(String(titleText));
        txtLayer.name = "O3D_Hero_Title";
        var tdProp = txtLayer.property("ADBE Text Properties").property("ADBE Text Document");
        var td = tdProp.value;
        td.fontSize = Math.max(36, Math.round(comp.height * 0.068));
        td.fillColor = [0.97, 0.98, 1.0];
        td.justification = ParagraphJustification.CENTER_JUSTIFY;
        tdProp.setValue(td);
        var pos = txtLayer.property("ADBE Transform Group").property("ADBE Position");
        pos.setValue([comp.width * 0.5, comp.height * 0.80]);

        // Smooth fade-in and fade-out opacity curve
        var op = txtLayer.property("ADBE Transform Group").property("ADBE Opacity");
        var tIn = Math.min(0.4, duration * 0.15);
        var tFadeInEnd = Math.min(1.1, duration * 0.3);
        var tFadeOutStart = Math.max(tFadeInEnd + 0.2, duration - 1.0);
        var tOut = Math.max(tFadeOutStart + 0.1, duration - 0.2);
        op.setValueAtTime(0, 0);
        op.setValueAtTime(tIn, 0);
        op.setValueAtTime(tFadeInEnd, 96);
        op.setValueAtTime(tFadeOutStart, 96);
        op.setValueAtTime(tOut, 0);

        if (subtitleText && String(subtitleText).length > 0) {
            var subLayer = comp.layers.addText(String(subtitleText));
            subLayer.name = "O3D_Hero_Subtitle";
            var stdProp = subLayer.property("ADBE Text Properties").property("ADBE Text Document");
            var std = stdProp.value;
            std.fontSize = Math.max(18, Math.round(comp.height * 0.026));
            std.fillColor = [0.78, 0.86, 0.95];
            std.justification = ParagraphJustification.CENTER_JUSTIFY;
            stdProp.setValue(std);
            subLayer.property("ADBE Transform Group").property("ADBE Position").setValue([comp.width * 0.5, comp.height * 0.865]);
            var sop = subLayer.property("ADBE Transform Group").property("ADBE Opacity");
            sop.setValueAtTime(0, 0);
            sop.setValueAtTime(tIn + 0.15, 0);
            sop.setValueAtTime(tFadeInEnd + 0.15, 84);
            sop.setValueAtTime(tFadeOutStart, 84);
            sop.setValueAtTime(tOut, 0);
        }
    }

    function _runAssembleFinishing(params) {
        app.newProject();
        app.project.bitsPerChannel = Number(params.bits_per_channel || 32);

        var width = Number(params.width || 1920);
        var height = Number(params.height || 1080);
        var fps = Number(params.fps || 24);
        var duration = Number(params.duration || 5.0);
        var compName = String(params.comp_name || "O3D_Main_Finishing");
        var layersCreated = [];
        var effectsApplied = [];

        var footageItem = null;
        if (params.input_path) {
            var seq = (params.is_sequence !== undefined) ? Boolean(params.is_sequence) : _isImageSequencePath(params.input_path);
            footageItem = _importFootage(params.input_path, seq, fps);
            if (!params.width && footageItem.width) width = footageItem.width;
            if (!params.height && footageItem.height) height = footageItem.height;
            if (!params.duration && footageItem.duration && footageItem.duration > 0) duration = footageItem.duration;
        }

        var comp = app.project.items.addComp(compName, width, height, 1.0, duration, fps);

        if (footageItem) {
            var baseLayer = comp.layers.add(footageItem);
            baseLayer.name = "O3D_Base_Plate";
            layersCreated.push(baseLayer.name);
        } else {
            var bg = comp.layers.addSolid([0.04, 0.05, 0.07], "O3D_Background_Solid", width, height, 1.0, duration);
            layersCreated.push(bg.name);
        }

        // Optional additive emission / mist / optical pass overlay
        if (params.emission_path) {
            var emItem = _importFootage(params.emission_path, _isImageSequencePath(params.emission_path), fps);
            var emLayer = comp.layers.add(emItem);
            emLayer.name = "O3D_Emission_Pass";
            emLayer.blendingMode = BlendingMode.ADD;
            emLayer.property("ADBE Transform Group").property("ADBE Opacity").setValue(Number(params.emission_opacity || 75));
            layersCreated.push(emLayer.name);
        }

        if (params.audio_path) {
            var audItem = _importFootage(params.audio_path, false, fps);
            var audLayer = comp.layers.add(audItem);
            audLayer.name = "O3D_Master_Audio";
            layersCreated.push(audLayer.name);
        }

        // Optical Glow / Halation adjustment layer
        if (params.glow_intensity !== 0 && params.enable_glow !== false) {
            var glowAdj = comp.layers.addSolid([1, 1, 1], "O3D_Optical_Glow", width, height, 1.0, duration);
            glowAdj.adjustmentLayer = true;
            var fxGrp = glowAdj.property("ADBE Effect Parade");
            if (_hasEffect("PE Deep Glow") && params.prefer_deep_glow !== false) {
                fxGrp.addProperty("PE Deep Glow");
                effectsApplied.push("PE Deep Glow");
            } else if (_hasEffect("ADBE Glo2")) {
                var gl = fxGrp.addProperty("ADBE Glo2");
                try {
                    gl.property("ADBE Glo2-0002").setValue(Number(params.glow_threshold || 78));
                    gl.property("ADBE Glo2-0003").setValue(Number(params.glow_radius || 42));
                    gl.property("ADBE Glo2-0004").setValue(Number(params.glow_intensity || 0.65));
                } catch (e) {}
                effectsApplied.push("ADBE Glo2");
            }
            layersCreated.push(glowAdj.name);
        }

        // Optional Subtle Film Grain adjustment layer
        if (params.grain && Number(params.grain) > 0) {
            var grainAdj = comp.layers.addSolid([1, 1, 1], "O3D_Film_Grain", width, height, 1.0, duration);
            grainAdj.adjustmentLayer = true;
            var gFx = grainAdj.property("ADBE Effect Parade");
            if (_hasEffect("ADBE Noise2")) {
                var ns = gFx.addProperty("ADBE Noise2");
                try {
                    ns.property("ADBE Noise2-0001").setValue(Number(params.grain) * 100.0);
                } catch (e) {}
                effectsApplied.push("ADBE Noise2");
            }
            layersCreated.push(grainAdj.name);
        }

        // Optional Cyberpunk / Telemetry HUD Reticle Overlay
        if (params.hud_text || params.enable_hud) {
            _addHudReticleLayer(comp, params.hud_text || "O3D // 24FPS // 32-BIT LINEAR", duration);
            layersCreated.push("O3D_HUD_Reticle");
        }

        // Optional Title / Subtitle Overlay
        if (params.title) {
            _addTitleLayer(comp, params.title, params.subtitle || "", duration);
            layersCreated.push("O3D_Hero_Title");
        }

        // Queue output item if out_video / out_path provided
        var rqItem = comp ? app.project.renderQueue.items.add(comp) : null;
        if (rqItem && params.out_path) {
            var om = rqItem.outputModule(1);
            om.file = new File(String(params.out_path));
        }

        var aepPath = String(params.out_aep || params.aep_path || "");
        if (!aepPath) {
            throw new Error("params.out_aep is required for assemble_finishing");
        }
        var aepFile = new File(aepPath);
        if (aepFile.parent && !aepFile.parent.exists) {
            aepFile.parent.create();
        }
        app.project.save(aepFile);

        return {
            ok: true,
            op: "assemble_finishing",
            ae_version: String(app.version),
            bits_per_channel: app.project.bitsPerChannel,
            comp_name: compName,
            width: width,
            height: height,
            fps: fps,
            duration: duration,
            aep_path: aepFile.fsName,
            layers_created: layersCreated,
            effects_applied: effectsApplied,
            available_notable_effects: _detectNotableEffects()
        };
    }

    // -------------------------------------------------------------------------
    // Main Dispatcher
    // -------------------------------------------------------------------------
    var receiptPath = $.getenv("O3D_RECEIPT_JSON") || "";
    var jobPath = $.getenv("O3D_AE_JOB_JSON") || "";
    var result = { ok: false, engine: "after_effects", error: "Uninitialized" };

    try {
        app.beginSuppressDialogs();
        if (!jobPath) {
            throw new Error("O3D_AE_JOB_JSON environment variable is not set.");
        }
        var job = _jsonParse(_readText(jobPath));
        if (job.receipt_path) {
            receiptPath = String(job.receipt_path);
        }
        var op = String(job.op || "probe");
        var params = job.params || {};

        if (op === "probe") {
            result = {
                ok: true,
                engine: "after_effects",
                op: "probe",
                ae_version: String(app.version),
                build_name: String(app.buildName || ""),
                notable_effects: _detectNotableEffects()
            };
        } else if (op === "assemble_finishing" || op === "build_and_render") {
            result = _runAssembleFinishing(params);
            result.engine = "after_effects";
        } else if (op === "run_script") {
            var sp = String(params.script_path || "");
            if (!sp) {
                throw new Error("params.script_path is required for run_script");
            }
            $.global.O3D_PARAMS = params.script_params || {};
            $.global.O3D_RECEIPT_PATH = receiptPath;
            var sf = new File(sp);
            if (!sf.exists) {
                throw new Error("Custom JSX script not found: " + sp);
            }
            var ret = $.evalFile(sf);
            result = {
                ok: true,
                engine: "after_effects",
                op: "run_script",
                ae_version: String(app.version),
                script_path: sf.fsName,
                script_return: (ret !== undefined) ? String(ret) : null
            };
        } else {
            throw new Error("Unsupported After Effects bridge op: " + op);
        }
    } catch (err) {
        result = {
            ok: false,
            engine: "after_effects",
            error: String(err && err.message ? err.message : err),
            line: err && err.line ? Number(err.line) : null
        };
    } finally {
        try {
            if (receiptPath) {
                var rf = new File(receiptPath);
                // Do not clobber receipt if a custom run_script already wrote one.
                if (!rf.exists || !result.ok) {
                    _writeText(receiptPath, _jsonStringify(result));
                }
            }
        } catch (wErr) {}
        try {
            app.endSuppressDialogs(false);
        } catch (e2) {}
        try {
            app.quit();
        } catch (e3) {}
    }
})();
