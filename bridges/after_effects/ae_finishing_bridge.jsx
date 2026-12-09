/* Omni3D Studio — Headless Adobe After Effects ExtendScript Bridge (ES3-compatible).
 *
 * Driven out-of-process by `o3d.engines.runners.run_after_effects_job(...)` via:
 *   AfterFX.exe -noui -s "$.evalFile('<this_script.jsx>');"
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
            "ADBE Exposure2",
            "ADBE Color Balance 2",
            "ADBE Vibrance",
            "ADBE CurvesCustom",
            "ADBE Extract",
            "ADBE Motion Blur",
            "ADBE Tint",
            "ADBE Camera Lens Blur",
            "ADBE Gaussian Blur 2",
            "ADBE Unsharp Mask2",
            "ADBE Optics Compensation",
            "CC Vignette",
            "VISINF Grain Implant",
            "ADBE Noise HLS Auto",
            "ADBE Noise2",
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

    function _resolveGlowThreshold255(params) {
        // AE ADBE Glo2-0002 always uses 0..255 scale even in 32-bit float comps (default 153 = 60%).
        // Passing legacy 78 washes out dark night midtones (~30%); highlight-only glow belongs in 205..225.
        if (params.glow_threshold_255 !== undefined && params.glow_threshold_255 !== null) {
            return Math.max(0, Math.min(255, Number(params.glow_threshold_255)));
        }
        if (params.glow_threshold !== undefined && params.glow_threshold !== null) {
            var raw = Number(params.glow_threshold);
            if (raw <= 1.0) {
                return Math.max(0, Math.min(255, raw * 255.0));
            }
            if (raw <= 100.0) {
                return Math.max(0, Math.min(255, raw * 2.55));
            }
            return Math.max(0, Math.min(255, raw));
        }
        return 208; // ~81.5% highlight-only threshold (zero washed shadows)
    }

    function _applyLocaleSafeTemplate(targetObj, candidates) {
        for (var i = 0; i < candidates.length; i++) {
            try {
                targetObj.applyTemplate(candidates[i]);
                return candidates[i];
            } catch (e) {}
        }
        return null;
    }

    function _addShiftChannelAlpha(layer, chIdx) {
        // chIdx: 2=Red, 3=Green, 4=Blue (verified on AE 2026 26.5.x)
        var sc = layer.property("ADBE Effect Parade").addProperty("ADBE Shift Channels");
        sc.property("ADBE Shift Channels-0001").setValue(chIdx);
        sc.property("ADBE Shift Channels-0002").setValue(chIdx);
        sc.property("ADBE Shift Channels-0003").setValue(chIdx);
        sc.property("ADBE Shift Channels-0004").setValue(chIdx);
        return sc;
    }

    function _applySatsueiMultiPassLayers(comp, footageItem, params, fps, width, height, duration, layersCreated, effectsApplied) {
        // True 32-bit Multi-Pass Anime Satsuei (`MaskRGB`: R=Hero, G=Highlight-Protected Props, B=Lights/Sky + optional DepthMist)
        var maskItem = _importFootage(params.mask_rgb_path, _isImageSequencePath(params.mask_rgb_path), fps);
        var mHero = comp.layers.add(maskItem);
        mHero.name = "O3D_Matte_R_Hero";
        _addShiftChannelAlpha(mHero, 2);
        mHero.enabled = false;

        var mProtect = comp.layers.add(maskItem);
        mProtect.name = "O3D_Matte_G_ProtectProps";
        _addShiftChannelAlpha(mProtect, 3);
        mProtect.enabled = false;

        var mLights = comp.layers.add(maskItem);
        mLights.name = "O3D_Matte_B_LightsSky";
        _addShiftChannelAlpha(mLights, 4);
        mLights.enabled = false;
        layersCreated.push(mHero.name, mProtect.name, mLights.name);

        // 1. Highlight-Protected Props/Drinks Layer (G-Matte isolated -> prevents blowout!)
        if (footageItem && _hasEffect("ADBE Lumetri")) {
            var lProt = comp.layers.add(footageItem);
            lProt.name = "O3D_Protect_HighlightGrade";
            var lumP = lProt.property("ADBE Effect Parade").addProperty("ADBE Lumetri");
            try {
                lumP.property("ADBE Lumetri-0011").setValue(Number(params.protect_exposure !== undefined ? params.protect_exposure : -0.10));
                lumP.property("ADBE Lumetri-0013").setValue(Number(params.protect_highlights !== undefined ? params.protect_highlights : -28));
                lumP.property("ADBE Lumetri-0015").setValue(Number(params.protect_whites !== undefined ? params.protect_whites : -14));
                lumP.property("ADBE Lumetri-0029").setValue(Number(params.protect_sharpen !== undefined ? params.protect_sharpen : 18));
            } catch (eLp) {}
            try { lProt.setTrackMatte(mProtect, TrackMatteType.ALPHA); } catch (eTm1) {}
            layersCreated.push(lProt.name);
            effectsApplied.push("ADBE Lumetri");
        }

        // 2. Hero Character Sculpt Layer (R-Matte isolated)
        if (footageItem && _hasEffect("ADBE Lumetri")) {
            var lHero = comp.layers.add(footageItem);
            lHero.name = "O3D_Hero_ColorSculpt";
            var lumH = lHero.property("ADBE Effect Parade").addProperty("ADBE Lumetri");
            try {
                lumH.property("ADBE Lumetri-0007").setValue(Number(params.hero_temp || 4));
                lumH.property("ADBE Lumetri-0013").setValue(Number(params.hero_highlights !== undefined ? params.hero_highlights : -8));
                lumH.property("ADBE Lumetri-0030").setValue(Number(params.hero_vibrance || 4));
            } catch (eLh) {}
            try { lHero.setTrackMatte(mHero, TrackMatteType.ALPHA); } catch (eTm2) {}
            layersCreated.push(lHero.name);
        }

        // 3. Optional 16-bit 3D DepthMist Aerial Perspective (strictly blurred & horizon-ramped)
        if (params.depth_mist_path) {
            var mistItem = _importFootage(params.depth_mist_path, _isImageSequencePath(params.depth_mist_path), fps);
            var mMist = comp.layers.add(mistItem);
            mMist.name = "O3D_Matte_3D_DepthMist";
            if (_hasEffect("ADBE Gaussian Blur 2")) {
                var gbM = mMist.property("ADBE Effect Parade").addProperty("ADBE Gaussian Blur 2");
                try {
                    gbM.property("ADBE Gaussian Blur 2-0001").setValue(24);
                    gbM.property("ADBE Gaussian Blur 2-0003").setValue(1);
                } catch (eGm) {}
            }
            mMist.enabled = false;
            var lMist = comp.layers.addSolid([0.10, 0.14, 0.36], "O3D_Depth_TwilightMist", width, height, 1.0, duration);
            if (_hasEffect("ADBE Ramp")) {
                var rp = lMist.property("ADBE Effect Parade").addProperty("ADBE Ramp");
                try {
                    // Horizon ramp clamp: rich twilight mist along lower valley, fading to black above horizon so sky stays crisp!
                    rp.property("ADBE Ramp-0001").setValue([width * 0.5, height * 0.36]);
                    rp.property("ADBE Ramp-0002").setValue([0.0, 0.0, 0.0, 1.0]);
                    rp.property("ADBE Ramp-0003").setValue([width * 0.5, height * 0.92]);
                    rp.property("ADBE Ramp-0004").setValue([0.11, 0.16, 0.40, 1.0]);
                } catch (eRp) {}
                effectsApplied.push("ADBE Ramp");
            }
            try { lMist.setTrackMatte(mMist, TrackMatteType.LUMA); } catch (eTm3) {}
            lMist.blendingMode = BlendingMode.SCREEN;
            lMist.property("ADBE Transform Group").property("ADBE Opacity").setValue(Number(params.mist_opacity || 14));
            layersCreated.push(mMist.name, lMist.name);
        }

        // 4. Controlled 3-Tier Exponential Deep Glow STRICTLY from Blue (Lights/Sky) Matte (VP-21 guard!)
        if (footageItem && _hasEffect("ADBE Glo2") && _hasEffect("ADBE Set Matte3")) {
            var lGlow = comp.layers.add(footageItem);
            lGlow.name = "O3D_LightsSky_DeepGlow_3Tier";
            var smG = lGlow.property("ADBE Effect Parade").addProperty("ADBE Set Matte3");
            try {
                smG.property("ADBE Set Matte3-0001").setValue(mLights.index);
                smG.property("ADBE Set Matte3-0002").setValue(3); // Blue channel
                smG.property("ADBE Set Matte3-0005").setValue(0);
            } catch (eSm) {}
            var baseThr = Number(params.satsuei_glow_thresh || 178);
            var tiers = [
                { th: baseThr, r: 14, inten: 0.30, compOrig: 3 },
                { th: Math.round(baseThr * 0.58), r: 54, inten: 0.22, compOrig: 2 },
                { th: Math.round(baseThr * 0.36), r: 135, inten: 0.14, compOrig: 2 }
            ];
            for (var ti = 0; ti < tiers.length; ti++) {
                var glT = lGlow.property("ADBE Effect Parade").addProperty("ADBE Glo2");
                try {
                    glT.property("ADBE Glo2-0002").setValue(tiers[ti].th);
                    glT.property("ADBE Glo2-0003").setValue(tiers[ti].r);
                    glT.property("ADBE Glo2-0004").setValue(tiers[ti].inten);
                    glT.property("ADBE Glo2-0005").setValue(tiers[ti].compOrig);
                    glT.property("ADBE Glo2-0006").setValue(2); // Screen
                    glT.property("ADBE Glo2-0007").setValue(1); // Original Colors
                } catch (eGt) {}
            }
            lGlow.blendingMode = BlendingMode.SCREEN;
            lGlow.property("ADBE Transform Group").property("ADBE Opacity").setValue(Number(params.satsuei_glow_opacity || 42));
            layersCreated.push(lGlow.name);
            effectsApplied.push("ADBE Glo2");
        }

        // 5. Optional Off-Screen Volumetric God-Rays (`CC Light Rays` strictly on B-Matte!)
        if (footageItem && params.ray_center && _hasEffect("CC Light Rays") && _hasEffect("ADBE Set Matte3")) {
            var lRay = comp.layers.add(footageItem);
            lRay.name = "O3D_Volumetric_GodRays";
            var smR = lRay.property("ADBE Effect Parade").addProperty("ADBE Set Matte3");
            try {
                smR.property("ADBE Set Matte3-0001").setValue(mLights.index);
                smR.property("ADBE Set Matte3-0002").setValue(3);
                smR.property("ADBE Set Matte3-0005").setValue(0);
            } catch (eSmr) {}
            var lr = lRay.property("ADBE Effect Parade").addProperty("CC Light Rays");
            try {
                lr.property("CC Light Rays-0001").setValue(Number(params.ray_intensity || 24));
                lr.property("CC Light Rays-0002").setValue(params.ray_center);
                lr.property("CC Light Rays-0003").setValue(Number(params.ray_radius || 280));
                lr.property("CC Light Rays-0007").setValue(1); // Color from Source
            } catch (eLr) {}
            lRay.blendingMode = BlendingMode.SCREEN;
            lRay.property("ADBE Transform Group").property("ADBE Opacity").setValue(Number(params.ray_opacity || 22));
            layersCreated.push(lRay.name);
            effectsApplied.push("CC Light Rays");
        }

        // 6. True Japanese Anime Backlit Light-Wrap (`パラ / エッジ透過`) on Hero Silhouette
        if (footageItem && _hasEffect("ADBE Set Matte3") && _hasEffect("ADBE Gaussian Blur 2")) {
            var lWrap = comp.layers.add(footageItem);
            lWrap.name = "O3D_Hero_Backlit_LightWrap";
            var smInv = lWrap.property("ADBE Effect Parade").addProperty("ADBE Set Matte3");
            try {
                smInv.property("ADBE Set Matte3-0001").setValue(mHero.index);
                smInv.property("ADBE Set Matte3-0002").setValue(1); // Red channel
                smInv.property("ADBE Set Matte3-0003").setValue(1); // Inverted = Background ONLY
                smInv.property("ADBE Set Matte3-0005").setValue(0);
            } catch (eSmi) {}
            var gbW = lWrap.property("ADBE Effect Parade").addProperty("ADBE Gaussian Blur 2");
            try {
                gbW.property("ADBE Gaussian Blur 2-0001").setValue(Number(params.light_wrap_blur || 24));
                gbW.property("ADBE Gaussian Blur 2-0003").setValue(1);
            } catch (eGbw) {}
            try { lWrap.setTrackMatte(mHero, TrackMatteType.ALPHA); } catch (eTm4) {}
            lWrap.blendingMode = BlendingMode.SCREEN;
            lWrap.property("ADBE Transform Group").property("ADBE Opacity").setValue(Number(params.light_wrap_opacity || 22));
            layersCreated.push(lWrap.name);
            effectsApplied.push("ADBE Gaussian Blur 2");
        }

        // 7. Preserve-Luminosity Shadow/Highlight Split Tone (`ADBE Color Balance 2`)
        if (params.enable_color_balance !== false && _hasEffect("ADBE Color Balance 2")) {
            var cbAdj = comp.layers.addSolid([1, 1, 1], "O3D_Satsuei_ColorBalance", width, height, 1.0, duration);
            cbAdj.adjustmentLayer = true;
            var cb = cbAdj.property("ADBE Effect Parade").addProperty("ADBE Color Balance 2");
            try {
                cb.property("ADBE Color Balance 2-0001").setValue(Number(params.cb_shadow_r !== undefined ? params.cb_shadow_r : -4));
                cb.property("ADBE Color Balance 2-0003").setValue(Number(params.cb_shadow_b !== undefined ? params.cb_shadow_b : 6));
                cb.property("ADBE Color Balance 2-0007").setValue(Number(params.cb_hi_r !== undefined ? params.cb_hi_r : 4));
                cb.property("ADBE Color Balance 2-0009").setValue(Number(params.cb_hi_b !== undefined ? params.cb_hi_b : -3));
                cb.property("ADBE Color Balance 2-0010").setValue(1); // Preserve Luminosity = ON
            } catch (eCb) {}
            layersCreated.push(cbAdj.name);
            effectsApplied.push("ADBE Color Balance 2");
        }
    }

    function _runAssembleFinishing(params) {
        // In AE -noui headless mode, app.project already exists as an empty project; calling app.newProject()
        // unconditionally can abort headless execution on AE 2026!
        if (!app.project) {
            app.newProject();
        }
        // Mandatory Disk-Cache Purge guard (VP-21: prevents stale AE_Cache reuse on overwritten matte sequences!)
        try {
            app.purge(PurgeTarget.ALL_CACHES);
        } catch (ePurge) {}
        app.project.bitsPerChannel = Number(params.bits_per_channel || 32);
        if (app.project.bitsPerChannel === 32) {
            try {
                app.project.workingSpace = String(params.working_space || "Rec.709 Gamma 2.4");
                app.project.linearizeWorkingSpace = (params.linearize_working_space !== false);
            } catch (eWs) {}
        }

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

        // Optional Multi-Pass 3D Satsuei Stack (`MaskRGB` + `DepthMist`) — bypasses flat global glow blowout!
        var usedMultiPass = false;
        if (params.mask_rgb_path) {
            _applySatsueiMultiPassLayers(comp, footageItem, params, fps, width, height, duration, layersCreated, effectsApplied);
            usedMultiPass = true;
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

        // Global Optical Glow / Halation adjustment layer (skipped when Multi-Pass B-Matte Deep Glow is active)
        if (!usedMultiPass && params.glow_intensity !== 0 && params.enable_glow !== false) {
            var glowAdj = comp.layers.addSolid([1, 1, 1], "O3D_Optical_Glow", width, height, 1.0, duration);
            glowAdj.adjustmentLayer = true;
            var fxGrp = glowAdj.property("ADBE Effect Parade");
            if (_hasEffect("PE Deep Glow") && params.prefer_deep_glow !== false) {
                fxGrp.addProperty("PE Deep Glow");
                effectsApplied.push("PE Deep Glow");
            } else if (_hasEffect("ADBE Glo2")) {
                var gl = fxGrp.addProperty("ADBE Glo2");
                try {
                    gl.property("ADBE Glo2-0002").setValue(_resolveGlowThreshold255(params));
                    gl.property("ADBE Glo2-0003").setValue(Number(params.glow_radius || 24));
                    gl.property("ADBE Glo2-0004").setValue(Number(params.glow_intensity || 0.25));
                } catch (e) {}
                effectsApplied.push("ADBE Glo2");
            }
            layersCreated.push(glowAdj.name);
        }

        // Optional Subtle Film Grain adjustment layer (prefer authentic VISINF Grain Implant in Final Output mode!)
        if (params.grain && Number(params.grain) > 0) {
            var grainAdj = comp.layers.addSolid([1, 1, 1], "O3D_Film_Grain", width, height, 1.0, duration);
            grainAdj.adjustmentLayer = true;
            var gFx = grainAdj.property("ADBE Effect Parade");
            var gVal = Number(params.grain);
            if (_hasEffect("VISINF Grain Implant")) {
                var gr = gFx.addProperty("VISINF Grain Implant");
                try {
                    // CRITICAL: Viewing Mode [0021]=3 is Final Output (default 1 renders a white preview box!)
                    gr.property("VISINF Grain Implant-0021").setValue(3);
                    gr.property("VISINF Grain Implant-0028").setValue(0); // Show Box = OFF
                    gr.property("VISINF Grain Implant-0008").setValue(gVal);
                    gr.property("VISINF Grain Implant-0007").setValue(Number(params.grain_size || 0.8));
                    gr.property("VISINF Grain Implant-0130").setValue(Number(params.grain_softness || 0.38));
                    gr.property("VISINF Grain Implant-0006").setValue(Number(params.grain_saturation || 0.2));
                } catch (eGr) {}
                effectsApplied.push("VISINF Grain Implant");
            } else if (_hasEffect("ADBE Noise HLS Auto")) {
                var nh = gFx.addProperty("ADBE Noise HLS Auto");
                try {
                    nh.property("ADBE Noise HLS Auto-0003").setValue(gVal * 8.0);
                    nh.property("ADBE Noise HLS Auto-0004").setValue(gVal * 2.0);
                } catch (eNh) {}
                effectsApplied.push("ADBE Noise HLS Auto");
            } else if (_hasEffect("ADBE Noise2")) {
                var ns = gFx.addProperty("ADBE Noise2");
                try {
                    ns.property("ADBE Noise2-0001").setValue(gVal * 100.0);
                } catch (eNs) {}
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

        // Queue output item with locale-safe Render Settings & Output Module templates (Chinese + English)
        var rqItem = comp ? app.project.renderQueue.items.add(comp) : null;
        if (rqItem) {
            _applyLocaleSafeTemplate(rqItem, ["最佳设置", "Best Settings"]);
            if (params.out_path) {
                var om = rqItem.outputModule(1);
                var outStr = String(params.out_path);
                if (/\.(tif|tiff)$/i.test(outStr) || outStr.indexOf("[#") >= 0) {
                    _applyLocaleSafeTemplate(om, [
                        "带有 Alpha 的 TIFF 序列 ",
                        "带有 Alpha 的 TIFF 序列",
                        "TIFF Sequence with Alpha"
                    ]);
                } else if (/\.mp4$/i.test(outStr)) {
                    _applyLocaleSafeTemplate(om, [
                        "H.264 - 匹配渲染设置 - 40 Mbps",
                        "H.264 - Match Render Settings - 40 Mbps",
                        "H.264 - 匹配渲染设置 - 15 Mbps",
                        "H.264 - Match Render Settings - 15 Mbps"
                    ]);
                }
                om.file = new File(outStr);
            }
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
        } else if (op === "assemble_finishing" || op === "assemble_satsuei_multipass" || op === "build_and_render") {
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
            if (app.project) {
                app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);
            }
        } catch (eClose) {}
        try {
            app.endSuppressDialogs(false);
        } catch (e2) {}
        try {
            app.quit();
        } catch (e3) {}
    }
})();
