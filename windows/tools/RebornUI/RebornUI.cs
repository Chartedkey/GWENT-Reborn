using System;
using System.IO;
using Box = RebornUI.ShopPlacement.Box;
using System.Collections.Generic;
using System.Reflection;
using CrimsonUI;
using GwentUnity;
using HarmonyLib;
using MelonLoader;
using UnityEngine;
using UnityEngine.UI;

[assembly: MelonInfo(typeof(RebornUI.StarterDeckMod), "RebornUI", "0.1.0", "GWENT Reborn")]
[assembly: MelonGame(null, null)]

namespace RebornUI
{
    public sealed class StarterDeckMod : MelonMod
    {
        private const string HarmonyId = "com.chartedkey.gwent-reborn.ui";
        private static StarterDeckMod instance;
        private HarmonyLib.Harmony harmony;
        private Tile tile;
        private bool locked;
        private bool failed;
        private static bool Russian { get { return Environment.GetEnvironmentVariable("REBORN_UI_LANGUAGE") == "ru"; } }
        private static string Title { get { return Russian ? "СТАРТОВАЯ КОЛОДА" : "STARTER DECK"; } }

        public override void OnInitializeMelon()
        {
            string mode = Environment.GetEnvironmentVariable("REBORN_UI_MODE");
            if (mode != "enabled" && mode != "locked") return;
            locked = mode == "locked";
            try
            {
                MethodInfo prepare = typeof(AppMainMenuShopState).GetMethod("PrepareUI",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.DeclaredOnly, null, Type.EmptyTypes, null);
                if (ReferenceEquals(prepare, null) || prepare.ReturnType != typeof(void))
                    throw new MissingMethodException("AppMainMenuShopState.PrepareUI()");
                Tile.Resolve();
                MethodInfo leave = typeof(AppMainMenuStateV2).GetMethod("OnLeaveState", new[] { typeof(int) });
                if (ReferenceEquals(leave, null) || leave.DeclaringType != typeof(AppMainMenuStateV2))
                    throw new MissingMethodException("AppMainMenuStateV2.OnLeaveState(int)");
                harmony = new HarmonyLib.Harmony(HarmonyId);
                instance = this;
                harmony.Patch(leave, prefix: Hook("LeaveMainMenu"));
                harmony.Patch(prepare, postfix: Hook("ShopPrepared"));
                Log("Tile experiment initialized (" + mode + ").");
            }
            catch (Exception error)
            {
                failed = true;
                instance = null;
                if (harmony != null)
                {
                    try { harmony.UnpatchSelf(); }
                    catch (Exception cleanup) { Log("Unpatch: " + cleanup); }
                }
                Log("Not enabled: " + error);
            }
        }

        private static HarmonyMethod Hook(string name)
        {
            return new HarmonyMethod(typeof(StarterDeckMod).GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic));
        }

        private static void ShopPrepared(AppMainMenuShopState __instance)
        {
            if (instance == null || instance.failed) return;
            instance.Guard(delegate
            {
                UIMainMenuWindow owner = Tile.FindWindow(__instance);
                if (owner == null || (instance.tile != null && instance.tile.Owner == owner)) return;
                instance.Clear();
                instance.tile = new Tile(owner, instance.locked, Title);
            });
        }

        private static void LeaveMainMenu()
        {
            if (instance != null) instance.Guard(instance.Clear);
        }

        public override void OnUpdate()
        {
            if (failed || tile == null) return;
            Guard(delegate
            {
                if (tile.Owner == null) Clear();
                else tile.Update();
            });
        }

        private void Guard(Action action)
        {
            try { action(); }
            catch (Exception error)
            {
                failed = true;
                Log("Disabled for this session: " + error);
                try { Clear(); }
                catch (Exception cleanup) { Log("Cleanup: " + cleanup); }
            }
        }

        private void Clear()
        {
            Tile old = tile;
            tile = null;
            if (old != null) old.Close();
        }

        private static void Log(string text)
        {
            MelonLogger.Msg("RebornUI: " + text);
            try
            {
                string log = Environment.GetEnvironmentVariable("REBORN_UI_LOG");
                if (!string.IsNullOrEmpty(log)) File.AppendAllText(log,
                    DateTime.UtcNow.ToString("u") + " " + text + Environment.NewLine);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        private sealed class Tile
        {
            private static FieldInfo sectionField, prefabField, contentField, titleField, titleLocalizationField,
                descriptionField, descriptionLocalizationField, artworkField, popupControlField, currentSectionField, binderField, assetLoaderField, mainCameraField, overlayCameraField,
                popupTitleField, popupBindingsField;
            private static MethodInfo highlightMethod;
            private static PropertyInfo textProperty;
            private readonly UIMainMenuWindow owner;
            private readonly bool locked;
            private readonly string title;
            private UIMainMenuPane pane, shopPane;
            private PopupPanel popup;
            private PopupData ownPopup;
            private bool starterArtwork, shopArtwork, attempted, closed, restoreFocus;
            private float artworkDeadline, popupDeadline;
            private Texture2D starterComposition;
            private string missingCardback;
            private bool compositionUnavailable;
            private int width, height;
            private bool fullscreen;
            private float scale;
            private Rect canvasPixels;
            private RectTransform content;
            private Canvas canvas;
            private readonly Vector3[] corners = new Vector3[4];

            internal UIMainMenuWindow Owner { get { return owner; } }

            private static FieldInfo Field(Type type, string name)
            {
                FieldInfo field = type.GetField(name, BindingFlags.Instance | BindingFlags.NonPublic);
                if (ReferenceEquals(field, null)) throw new MissingFieldException(type.FullName, name);
                return field;
            }

            internal static void Resolve()
            {
                sectionField = Field(typeof(MainMenuSectionState), "m_Section");
                prefabField = Field(typeof(UIMainMenuWindow), "m_PanePrefab");
                contentField = Field(typeof(UIMainMenuWindow), "m_ContentDir");
                titleField = Field(typeof(UIMainMenuPane), "m_Title");
                titleLocalizationField = Field(typeof(UIMainMenuPane), "m_TitleLocalization");
                descriptionField = Field(typeof(UIMainMenuPane), "m_Description");
                descriptionLocalizationField = Field(typeof(UIMainMenuPane), "m_DescriptionLocalization");
                artworkField = Field(typeof(UIMainMenuPane), "m_RawImage");
                assetLoaderField = Field(typeof(UIMainMenuPane), "m_AssetLoader");
                popupControlField = Field(typeof(PopupPanel), "m_Control");
                popupTitleField = Field(typeof(PopupControl), "m_TitleLabel");
                popupBindingsField = Field(typeof(PopupControl), "m_Bindings");
                currentSectionField = Field(typeof(UIMainMenuContentPanel), "m_CurrentSection");
                binderField = Field(typeof(UIMainMenuWindow), "m_Binder");
                mainCameraField = Field(typeof(UIPanelSorter), "m_UIMainCamera");
                overlayCameraField = Field(typeof(UIPanelSorter), "m_UIOverlayCamera");
                highlightMethod = typeof(UIMainMenuWindow).GetMethod("HandleChildPaneHighlight",
                    BindingFlags.Instance | BindingFlags.NonPublic, null,
                    new[] { typeof(UIMainMenuPane), typeof(bool) }, null);
                if (ReferenceEquals(highlightMethod, null)) throw new MissingMethodException("HandleChildPaneHighlight");
                textProperty = titleField.FieldType.GetProperty("text", typeof(string));
                if (ReferenceEquals(textProperty, null) || !textProperty.CanWrite)
                    throw new MissingMemberException("Native pane title property.");
                Type[] signature = { typeof(EMainMenuPane?), typeof(Action), typeof(UIMainMenuPane.PaneType), typeof(MainMenuPaneVisual) };
                if (ReferenceEquals(typeof(UIMainMenuWindow).GetMethod("CreatePane", signature), null))
                    throw new MissingMethodException("UIMainMenuWindow.CreatePane");
            }

            internal static UIMainMenuWindow FindWindow(AppMainMenuShopState state)
            {
                var section = (UIMainMenuSection)sectionField.GetValue(state);
                if (section == null || section.SectionType != EMainMenuSection.Shop) return null;
                foreach (UIMainMenuWindow window in section.Windows)
                {
                    var panes = window.Panes;
                    if (panes.Count == 3 && panes[0].Kind == EMainMenuPane.Shop &&
                        panes[1].Kind == EMainMenuPane.ShopGems && panes[2].Kind == EMainMenuPane.OpenKeg)
                        return window;
                }
                Log("Skipped: expected Card Kegs, Meteorite Powder and Open Keg with no extra trading panes.");
                return null;
            }

            internal Tile(UIMainMenuWindow owner, bool locked, string title)
            {
                this.owner = owner;
                this.locked = locked;
                this.title = title;
            }

            private bool IsCurrentShop()
            {
                if (owner == null || !owner.gameObject.activeInHierarchy) return false;
                UIMainMenuContentPanel panel = owner.ParentSection.ParentContentPanel;
                return panel.IsEnabled && ReferenceEquals(currentSectionField.GetValue(panel), owner.ParentSection);
            }

            private bool Visible()
            {
                return IsCurrentShop() && owner.ParentSection.ParentContentPanel.NavigationActive;
            }

            private void AddPanes()
            {
                content = (RectTransform)contentField.GetValue(owner);
                var prefab = (UIMainMenuPane)prefabField.GetValue(owner);
                canvas = content == null ? null : content.GetComponentInParent<Canvas>();
                if (canvas == null || prefab == null || artworkField.GetValue(prefab) == null)
                {
                    Log("Skipped: the Shop Canvas or native pane prefab is unavailable at " + Screen.width + "x" + Screen.height + ".");
                    return;
                }
                canvas = canvas.rootCanvas;
                Canvas.ForceUpdateCanvases();
                UIMainMenuPane[] stock = { owner.Panes[0], owner.Panes[1], owner.Panes[2] };
                Box first = Bounds(stock[0].transform), second = Bounds(stock[1].transform), third = Bounds(stock[2].transform);
                Box viewport;
                string viewportFailure;
                bool projected = TryViewport(out viewport, out viewportFailure);
                LogPlayReference();
                Log(string.Format(System.Globalization.CultureInfo.InvariantCulture,
                    "Shop geometry: screen={0}x{1}, fullscreen={2}, canvas scale={3:0.###}, canvas pixels={4}, container={5}, " +
                    "visible={6}; Card Kegs [{7}], Meteorite Powder [{8}], Open Keg [{9}]",
                    Screen.width, Screen.height, Screen.fullScreen, canvas.scaleFactor, canvas.pixelRect, Bounds(content),
                    projected ? viewport + ", available after Open Keg=" +
                        (viewport.Right - third.Right).ToString("0.##", System.Globalization.CultureInfo.InvariantCulture)
                        + " content units" : "unknown (projection failed)", first, second, third));
                if (!projected)
                {
                    Log("Skipped viewport: " + viewportFailure + ".");
                    return;
                }

                Box starter, shop;
                string reason;
                if (!ShopPlacement.TryPlan(viewport, first, second, third, out starter, out shop, out reason))
                {
                    Log("Skipped: " + reason + ".");
                    return;
                }
                Log("Shop plan: Starter Deck [" + starter + "], Reborn Shop [" + shop + "].");
                if (Obstructed(starter, shop))
                {
                    Log("Skipped: a neighbouring carousel window already occupies one of the proposed positions.");
                    return;
                }

                try
                {
                    pane = CreatePane("RebornUI.StarterDeck", title, Open, starter);
                    shopPane = CreatePane("RebornUI.RebornShop", "REBORN SHOP", delegate { }, shop);
                    pane.SetEnabled(!locked);
                    shopPane.SetEnabled(false);
                    Canvas.ForceUpdateCanvases();
                    Box actualStart = Bounds(pane.transform), actualShop = Bounds(shopPane.transform);
                    Log("Shop result: Starter Deck [" + actualStart + "], Reborn Shop [" + actualShop + "].");
                    if (!first.SamePosition(Bounds(stock[0].transform)) || !second.SamePosition(Bounds(stock[1].transform)) ||
                        !third.SamePosition(Bounds(stock[2].transform)) || !starter.SamePosition(actualStart) ||
                        !shop.SamePosition(actualShop) || !viewport.Covers(actualStart) || !viewport.Covers(actualShop) ||
                        Obstructed(actualStart, actualShop))
                    {
                        RemovePanes();
                        Log("Skipped: native layout moved an original tile, moved the new tiles, or clipped/obstructed their slots.");
                        return;
                    }

                    starterArtwork = shopArtwork = false;
                    artworkDeadline = Time.realtimeSinceStartup + 3f;
                    UpdateArtwork();
                    Log("Shop extension created (Starter Deck " + (locked ? "locked" : "enabled") + "; Reborn Shop locked).");
                }
                catch
                {
                    RemovePanes();
                    throw;
                }
            }

            private UIMainMenuPane CreatePane(string name, string label, Action click, Box slot)
            {
                var existing = new List<Transform>();
                foreach (Transform child in content) existing.Add(child);
                UIMainMenuPane created = null;
                try
                {
                    created = owner.CreatePane(null, click, UIMainMenuPane.PaneType.Normal);
                    created.gameObject.name = name;
                    LayoutElement layout = created.GetComponent<LayoutElement>();
                    if (layout == null) throw new InvalidOperationException("Native tile LayoutElement missing.");
                    // Keep the new controls in native input navigation, but
                    // exclude their rects from the original three-tile layout.
                    layout.ignoreLayout = true;
                    RectTransform rect = (RectTransform)created.transform;
                    rect.anchorMin = rect.anchorMax = new Vector2(0, 0.5f);
                    rect.sizeDelta = new Vector2(slot.Width, slot.Height);
                    rect.localScale = Vector3.one;
                    rect.localPosition = new Vector3(slot.Left + rect.pivot.x * slot.Width,
                        slot.Bottom + rect.pivot.y * slot.Height, 0);
                    SetLabel(created, titleField, titleLocalizationField, label);
                    SetLabel(created, descriptionField, descriptionLocalizationField, string.Empty);
                    return created;
                }
                catch
                {
                    if (created == null)
                    {
                        foreach (Transform child in content)
                        {
                            if (existing.Contains(child)) continue;
                            created = child.GetComponent<UIMainMenuPane>();
                            if (created != null && !created.Kind.HasValue) break;
                            created = null;
                        }
                    }
                    RemovePane(created);
                    throw;
                }
            }

            private void UpdateArtwork()
            {
                // Both source panes share this window's lifetime. Reuse art
                // already loaded by the native menu, without binding its actions.
                if (starterComposition == null && !compositionUnavailable)
                {
                    try
                    {
                        starterComposition = StarterDeckArtwork.TryCreate(out missingCardback);
                        if (starterComposition != null) starterArtwork = false;
                    }
                    catch (Exception error)
                    {
                        compositionUnavailable = true;
                        Log("Starter Deck artwork could not be composed; using native menu art: " + error);
                    }
                }

                if (starterComposition != null && !starterArtwork)
                    ApplyStarterComposition();
                if (starterComposition == null && !starterArtwork)
                    starterArtwork = CopyStockArtwork(owner.Panes[0], pane, "Starter Deck", "Card Kegs");
                if (!shopArtwork)
                    shopArtwork = CopyStockArtwork(owner.Panes[2], shopPane, "Reborn Shop", "Open Keg");
            }

            private void ApplyStarterComposition()
            {
                var image = (RawImage)artworkField.GetValue(pane);
                var loader = (Component)assetLoaderField.GetValue(pane);
                Rect target = image.rectTransform.rect;
                float uvWidth = 1f, uvHeight = 1f;
                if (target.width > 0 && target.height > 0)
                {
                    float ratio = (target.width * starterComposition.height) / (target.height * starterComposition.width);
                    uvWidth = Mathf.Max(1f, ratio);
                    uvHeight = Mathf.Max(1f, 1f / ratio);
                }
                image.texture = starterComposition;
                image.uvRect = new Rect((1f - uvWidth) / 2f, (1f - uvHeight) / 2f, uvWidth, uvHeight);
                image.gameObject.SetActive(true);
                if (loader != null) loader.gameObject.SetActive(false);
                starterArtwork = true;
                Log("Starter Deck uses original faction cardbacks: Skellige, Northern, Monsters, Nilfgaard, Scoiatael.");
            }

            private static bool CopyStockArtwork(UIMainMenuPane source, UIMainMenuPane target, string label, string donor)
            {
                var sourceArt = (RawImage)artworkField.GetValue(source);
                var targetArt = (RawImage)artworkField.GetValue(target);
                var sourceLoader = (Component)assetLoaderField.GetValue(source);
                var targetLoader = (Component)assetLoaderField.GetValue(target);
                var icon = sourceLoader == null ? null : sourceLoader.GetComponent<Image>();
                var destination = targetLoader == null ? null : targetLoader.GetComponent<Image>();
                if (icon != null && icon.gameObject.activeSelf && icon.sprite != null && destination != null)
                {
                    destination.sprite = icon.sprite;
                    destination.gameObject.SetActive(true);
                    targetArt.gameObject.SetActive(false);
                    Log(label + " uses the native " + donor + " sprite.");
                    return true;
                }
                if (sourceArt == null || !sourceArt.gameObject.activeSelf || sourceArt.texture == null)
                    return false;
                targetArt.texture = sourceArt.texture;
                targetArt.uvRect = sourceArt.uvRect;
                targetArt.gameObject.SetActive(true);
                if (targetLoader != null) targetLoader.gameObject.SetActive(false);
                Log(label + " uses the native " + donor + " texture.");
                return true;
            }

            private static void SetLabel(UIMainMenuPane pane, FieldInfo text, FieldInfo localization, string value)
            {
                ((Behaviour)localization.GetValue(pane)).enabled = false;
                textProperty.SetValue(text.GetValue(pane), value, null);
            }

            private Box Bounds(Transform transform)
            {
                ((RectTransform)transform).GetWorldCorners(corners);
                Vector3 first = content.InverseTransformPoint(corners[0]);
                float minX = first.x, maxX = first.x, minY = first.y, maxY = first.y;
                for (int i = 1; i < corners.Length; ++i)
                {
                    Vector3 point = content.InverseTransformPoint(corners[i]);
                    minX = Math.Min(minX, point.x); maxX = Math.Max(maxX, point.x);
                    minY = Math.Min(minY, point.y); maxY = Math.Max(maxY, point.y);
                }
                return new Box(minX, minY, maxX, maxY);
            }

            private static string PathName(Transform item)
            {
                string name = item.name;
                while (item.parent != null)
                {
                    item = item.parent;
                    name = item.name + "/" + name;
                }
                return name;
            }

            private static string CameraName(Camera camera)
            {
                return camera == null ? "none" : PathName(camera.transform);
            }

            private Camera FindViewportCamera(out string source)
            {
                source = "screen-space";
                if (canvas.renderMode == RenderMode.ScreenSpaceOverlay) return null;
                if (canvas.renderMode == RenderMode.ScreenSpaceCamera)
                {
                    source = canvas.worldCamera == null ? "screen-space without a render camera" : "Canvas.worldCamera";
                    return canvas.worldCamera;
                }

                // CrimsonUI's sorter places the stock panel, including its
                // position, depth and scale relative to this camera. The
                // worldCamera field can be null on a rendered WorldSpace Canvas.
                var ui = GwentUIManager.Instance;
                UIPanelSorter sorter = ui == null ? null : ui.PanelSorter;
                if (sorter != null && (canvas == sorter.MainCanvas || canvas == sorter.OverlayCanvas))
                {
                    bool main = canvas == sorter.MainCanvas;
                    var configured = (Camera)(main ? mainCameraField : overlayCameraField).GetValue(sorter);
                    source = main ? "UIPanelSorter.m_UIMainCamera" : "UIPanelSorter.m_UIOverlayCamera";
                    if (configured != null) return configured;
                    source += " unset; native Camera.main fallback";
                    return Camera.main;
                }
                source = "Canvas.worldCamera (Canvas outside the native sorter)";
                return canvas.worldCamera;
            }

            private static Box PixelBox(Rect rect)
            {
                return new Box(rect.xMin, rect.yMin, rect.xMax, rect.yMax);
            }

            private bool TryViewport(out Box viewport, out string reason)
            {
                viewport = default(Box);
                reason = string.Empty;
                string cameraSource;
                Camera camera = FindViewportCamera(out cameraSource);
                Log("Shop viewport: canvas=" + PathName(canvas.transform) + ", content=" + PathName(content) +
                    ", mode=" + canvas.renderMode + ", Canvas.worldCamera=" + CameraName(canvas.worldCamera) +
                    ", chosen camera=" + CameraName(camera) + " (" + cameraSource + ").");
                Box canvasPixels = PixelBox(canvas.pixelRect);
                Box pixels = canvasPixels.Intersect(new Box(0, 0, Screen.width, Screen.height));
                if (!pixels.IsUsable)
                {
                    reason = "Canvas pixel rect and screen do not intersect";
                    return false;
                }
                if (canvas.renderMode == RenderMode.WorldSpace && camera == null)
                {
                    reason = "WorldSpace Canvas has no camera from " + cameraSource;
                    return false;
                }
                if (camera != null)
                {
                    Log("Shop camera: pixelRect=" + camera.pixelRect + ", targetDisplay=" + camera.targetDisplay +
                        ", depth=" + camera.depth + ", orthographic=" + camera.orthographic +
                        ", layer=" + content.gameObject.layer + ", cullingMask=0x" + camera.cullingMask.ToString("X8") + ".");
                    if (!camera.isActiveAndEnabled)
                    {
                        reason = "selected camera is inactive or disabled";
                        return false;
                    }
                    if (camera.targetTexture != null || camera.targetDisplay != canvas.targetDisplay)
                    {
                        reason = "selected camera renders to a texture or a different display";
                        return false;
                    }
                    if ((camera.cullingMask & (1 << content.gameObject.layer)) == 0)
                    {
                        reason = "selected camera does not render the Shop content layer";
                        return false;
                    }
                    pixels = pixels.Intersect(PixelBox(camera.pixelRect));
                    if (!pixels.IsUsable)
                    {
                        reason = "camera pixel rect does not intersect the Canvas/screen viewport";
                        return false;
                    }
                }

                Log("Shop projection: input pixels [" + pixels + "], " +
                    (camera == null ? "Canvas rect ratio to world/local" : "native camera rays to the Shop rect plane") + ".");
                if (!ProjectViewport(camera, pixels, canvasPixels, out viewport, out reason)) return false;
                Log("Shop projection: unmasked viewport [" + viewport + "].");
                bool masked = false;
                for (Transform current = content; current != null; current = current.parent)
                {
                    var mask = current.GetComponent<Mask>();
                    var rectangular = current.GetComponent<RectMask2D>();
                    bool isMask = mask != null && mask.isActiveAndEnabled;
                    bool isRectMask = rectangular != null && rectangular.isActiveAndEnabled;
                    if (!isMask && !isRectMask) continue;
                    masked = true;
                    Box bounds = Bounds(current);
                    viewport = viewport.Intersect(bounds);
                    Log("Shop mask: " + PathName(current) + " (" + (isMask ? "Mask" : "") +
                        (isMask && isRectMask ? "+" : "") + (isRectMask ? "RectMask2D" : "") +
                        ") [" + bounds + "]; intersection [" + viewport + "].");
                    if (!viewport.IsUsable && reason.Length == 0)
                        reason = "active mask empties viewport at " + PathName(current);
                }
                if (!masked) Log("Shop masks: no active ancestor masks; carousel neighbour collision check remains enabled.");
                return reason.Length == 0;
            }

            private bool ProjectViewport(Camera camera, Box pixels, Box canvasPixels, out Box viewport, out string reason)
            {
                viewport = default(Box);
                reason = string.Empty;
                var points = new Vector2[4];
                RectTransform root = canvas.transform as RectTransform;
                if (camera == null && (root == null || !PixelBox(root.rect).IsUsable))
                {
                    reason = "screen-space Canvas has no usable root RectTransform";
                    return false;
                }
                content.GetWorldCorners(corners);
                Vector3 normal = Vector3.Cross(corners[1] - corners[0], corners[3] - corners[0]);
                if (camera != null && normal.sqrMagnitude < 0.00000001f)
                {
                    reason = "Shop world-space rect is degenerate";
                    return false;
                }
                Plane plane = new Plane(normal, corners[0]);
                for (int i = 0; i < points.Length; ++i)
                {
                    Vector2 pixel = new Vector2(i < 2 ? pixels.Left : pixels.Right, i == 0 || i == 3 ? pixels.Bottom : pixels.Top);
                    Vector3 world;
                    if (camera == null)
                    {
                        Rect rect = root.rect;
                        world = root.TransformPoint(new Vector3(
                            rect.xMin + (pixel.x - canvasPixels.Left) / canvasPixels.Width * rect.width,
                            rect.yMin + (pixel.y - canvasPixels.Bottom) / canvasPixels.Height * rect.height, 0));
                    }
                    else
                    {
                        Ray ray = camera.ScreenPointToRay(pixel);
                        float distance;
                        if (!plane.Raycast(ray, out distance))
                        {
                            reason = "native camera ray misses or intersects behind the camera at corner " + i + " " + pixel;
                            return false;
                        }
                        world = ray.GetPoint(distance);
                        float depth = camera.WorldToScreenPoint(world).z;
                        if (float.IsNaN(depth) || depth < camera.nearClipPlane || depth > camera.farClipPlane)
                        {
                            reason = "projected Shop plane falls outside the camera clip range at corner " + i + " " + pixel;
                            return false;
                        }
                    }
                    Vector3 local = content.InverseTransformPoint(world);
                    points[i] = new Vector2(local.x, local.y);
                    Log("Shop projection corner " + i + ": pixel " + pixel + " -> content " + points[i] + ".");
                }
                if (!ShopPlacement.TryViewportBox(points[0].x, points[0].y, points[1].x, points[1].y,
                    points[2].x, points[2].y, points[3].x, points[3].y, out viewport))
                {
                    reason = "projected viewport is non-finite, inverted, empty, or not aligned to the Shop axes";
                    return false;
                }
                return true;
            }

            private void LogPlayReference()
            {
                foreach (UIMainMenuSection section in owner.ParentSection.ParentContentPanel.Sections)
                {
                    if (section == null || section.SectionType != EMainMenuSection.Multiplayer) continue;
                    foreach (UIMainMenuWindow window in section.Windows)
                    {
                        if (window == null || window.Panes.Count != 5) continue;
                        var sizes = new List<string>();
                        foreach (UIMainMenuPane item in window.Panes)
                        {
                            if (item != null)
                            {
                                Box bounds = Bounds(item.transform);
                                sizes.Add(item.Kind + " " + bounds.Width.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture));
                            }
                        }
                        Log("Play geometry reference: widths in Shop content units [" + string.Join(", ", sizes.ToArray()) +
                            "]; Shop uses its own viewport and clipping.");
                        return;
                    }
                }
            }

            private bool Obstructed(Box starter, Box shop)
            {
                foreach (UIMainMenuSection section in owner.ParentSection.ParentContentPanel.Sections)
                {
                    if (section == null || section == owner.ParentSection || !section.gameObject.activeInHierarchy) continue;
                    foreach (UIMainMenuWindow window in section.Windows)
                    {
                        if (window == null || !window.gameObject.activeInHierarchy) continue;
                        foreach (UIMainMenuPane item in window.Panes)
                        {
                            if (item == null || !item.gameObject.activeInHierarchy) continue;
                            Box other = Bounds(item.transform);
                            if (starter.Overlaps(other) || shop.Overlaps(other)) return true;
                        }
                    }
                }
                return false;
            }

            internal void Update()
            {
                bool current = IsCurrentShop();
                bool resized = width != Screen.width || height != Screen.height || fullscreen != Screen.fullScreen ||
                    (canvas != null && (scale != canvas.scaleFactor || canvasPixels != canvas.pixelRect));
                if (resized && attempted)
                {
                    ClosePopup(false);
                    RemovePanes();
                    attempted = false;
                }

                if (!attempted && Visible() && owner.ParentSection.ParentContentPanel.GetTransitionPercentage() >= 0.99f)
                {
                    attempted = true;
                    width = Screen.width;
                    height = Screen.height;
                    fullscreen = Screen.fullScreen;
                    AddPanes();
                    if (canvas != null) { scale = canvas.scaleFactor; canvasPixels = canvas.pixelRect; }
                }

                if (pane != null && shopPane != null)
                {
                    // Reuse the validated positions while the native carousel
                    // moves. Suppress the pair whenever a neighbour covers them.
                    bool show = current && !Obstructed(Bounds(pane.transform), Bounds(shopPane.transform));
                    if (pane.gameObject.activeSelf != show)
                    {
                        pane.gameObject.SetActive(show);
                        shopPane.gameObject.SetActive(show);
                    }

                    if (artworkDeadline > 0f && show)
                    {
                        UpdateArtwork();
                        if ((starterComposition != null || compositionUnavailable) && starterArtwork && shopArtwork)
                            artworkDeadline = 0f;
                        else if (Time.realtimeSinceStartup > artworkDeadline)
                        {
                            artworkDeadline = 0f;
                            if (!compositionUnavailable && starterComposition == null)
                            {
                                compositionUnavailable = true;
                                Log("Starter Deck: native cardbacks unavailable (" + missingCardback + "); using menu art.");
                            }
                            if (!starterArtwork && !CopyStockArtwork(owner.Panes[1], pane, "Starter Deck", "Meteorite Powder") &&
                                !CopyStockArtwork(owner.Panes[2], pane, "Starter Deck", "Open Keg"))
                                Log("Starter Deck: native menu artwork failed to load; leaving the frame intact.");
                            if (!shopArtwork) Log("Reborn Shop: Open Keg artwork failed to load.");
                        }
                    }
                }

                if (!current && ownPopup != null) ClosePopup(false);
                else UpdatePopup();
            }

            private void Open()
            {
                if (closed || locked || ownPopup != null || pane == null || !pane.IsEnabled || !Visible()) return;
                try
                {
                    popup = GwentUIManager.Instance.PopupManager;
                    if (popup == null || popup.IsPopupVisible()) return;
                    var control = (PopupControl)popupControlField.GetValue(popup);
                    if (control == null || control.CurrentPopupData != null) return;

                    ownPopup = new PopupData
                    {
                        title = title, titleIsLocKey = false, messageIsLocKey = false,
                        message = Russian ? "Просмотр стартовых колод пока недоступен." : "Starter decks are not yet available."
                    };
                    ownPopup.ValidResults.Add(PopupData.EResult.Cancel);
                    ownPopup.OnDataCleanup.AddListener(PopupCleaned);
                    popupDeadline = Time.realtimeSinceStartup + 2f;
                    popup.ShowPopupGeneric(ownPopup);
                    Log("Requested the native Starter Deck dialog.");
                }
                catch (Exception error)
                {
                    Log("Cannot open Starter Deck: " + error);
                    ClosePopup(true);
                }
            }

            private void UpdatePopup()
            {
                if (popup == null) return;
                var control = (PopupControl)popupControlField.GetValue(popup);
                if (ownPopup != null)
                {
                    if (control != null && ReferenceEquals(control.CurrentPopupData, ownPopup) && !ownPopup.HasResult)
                    {
                        if (Input.GetKeyDown(KeyCode.Escape))
                        {
                            ClosePopup(true);
                            return;
                        }
                        if (control.Visibility == CrimsonUIBehaviour.EVisibility.Visible)
                        {
                            var label = (Component)popupTitleField.GetValue(control);
                            var bindings = (Dictionary<PopupData.EResult, PopupControl.PopupBinding>)popupBindingsField.GetValue(control);
                            PopupControl.PopupBinding cancel;
                            if (label != null && label.gameObject.activeInHierarchy &&
                                bindings.TryGetValue(PopupData.EResult.Cancel, out cancel) && cancel.Pair != null &&
                                cancel.Pair.Button != null && cancel.Pair.Button.gameObject.activeInHierarchy)
                            {
                                if (popupDeadline > 0f) Log("Native Starter Deck dialog is visible with its cancel button.");
                                popupDeadline = 0f;
                                return;
                            }
                        }
                    }
                    if (!ownPopup.HasResult && (popupDeadline == 0f || Time.realtimeSinceStartup > popupDeadline))
                    {
                        Log("Native Starter Deck dialog or its controls did not become visible; closing it.");
                        ClosePopup(true);
                    }
                }

                if (restoreFocus && control != null && control.Visibility == CrimsonUIBehaviour.EVisibility.Hidden)
                {
                    if (!IsCurrentShop()) restoreFocus = false;
                    else if (Visible() && pane != null && pane.gameObject.activeInHierarchy)
                    {
                        restoreFocus = false;
                        pane.Select();
                    }
                }
            }

            private void PopupCleaned()
            {
                ownPopup = null;
                restoreFocus = !closed;
            }

            private void ClosePopup(bool focus)
            {
                PopupData data = ownPopup;
                ownPopup = null;
                restoreFocus = focus;
                if (data == null) return;
                data.OnDataCleanup.RemoveListener(PopupCleaned);
                if (popup != null) popup.ClosePopup(data);
            }

            private void RemovePanes()
            {
                UIMainMenuPane starter = pane, shop = shopPane;
                pane = null;
                shopPane = null;
                try { RemovePane(shop); }
                finally { RemovePane(starter); }
            }

            private void RemovePane(UIMainMenuPane owned)
            {
                if (owned == null) return;
                try
                {
                    if (owner != null && owner.CurrentlySelectedChild == owned && Visible() && owner.Panes.Count >= 3)
                        owner.Panes[2].Select();
                    owned.gameObject.SetActive(false);
                    if (owner == null) return;
                    var binder = (RedTools.EventBinder)binderField.GetValue(owner);
                    var highlight = (Action<UIMainMenuPane, bool>)Delegate.CreateDelegate(
                        typeof(Action<UIMainMenuPane, bool>), owner, highlightMethod);
                    binder.UnBind(owned.OnHighlightChanged, highlight);
                    owner.Panes.Remove(owned);
                    if (owner.GetChildren().Contains(owned)) owner.RemoveChild(owned);
                }
                finally { UnityEngine.Object.Destroy(owned.gameObject); }
            }

            internal void Close()
            {
                closed = true;
                try { ClosePopup(false); }
                finally
                {
                    try { RemovePanes(); }
                    finally
                    {
                        if (starterComposition != null) UnityEngine.Object.Destroy(starterComposition);
                        starterComposition = null;
                    }
                }
            }
        }
    }
}
