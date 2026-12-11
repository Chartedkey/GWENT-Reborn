using System;
using System.IO;
using Box = RebornUI.ShopPlacement.Box;
using System.Collections.Generic;
using System.Reflection;
using CrimsonUI;
using GwentUnity;
using GwentGameplay;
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
                descriptionField, descriptionLocalizationField, artworkField, popupControlField, currentSectionField, binderField, assetLoaderField;
            private static MethodInfo highlightMethod;
            private static PropertyInfo textProperty;
            private readonly UIMainMenuWindow owner;
            private readonly bool locked;
            private readonly string title;
            private UIMainMenuPane pane, shopPane;
            private PopupPanel popup;
            private PopupData ownPopup;
            private GameObject backdrop;
            private CardViewFactory artFactory;
            private CardView factionCard;
            private bool artReady, attempted, closed, restoreFocus;
            private bool menuVisible;
            private int width, height, readyFrames, artFrames;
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
                currentSectionField = Field(typeof(UIMainMenuContentPanel), "m_CurrentSection");
                binderField = Field(typeof(UIMainMenuWindow), "m_Binder");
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

            private bool Visible()
            {
                if (owner == null || !owner.gameObject.activeInHierarchy) return false;
                UIMainMenuContentPanel content = owner.ParentSection.ParentContentPanel;
                return content.IsEnabled && content.NavigationActive &&
                    ReferenceEquals(currentSectionField.GetValue(content), owner.ParentSection);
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
                bool projected = TryViewport(out viewport);
                Log(string.Format(System.Globalization.CultureInfo.InvariantCulture,
                    "Shop geometry: screen={0}x{1}, fullscreen={2}, canvas scale={3:0.###}, canvas pixels={4}, container={5}, " +
                    "visible={6}, available width after Open Keg={7:0.##} content units; Card Kegs [{8}], Meteorite Powder [{9}], Open Keg [{10}]",
                    Screen.width, Screen.height, Screen.fullScreen, canvas.scaleFactor, canvas.pixelRect,
                    Bounds(content), viewport, viewport.Right - third.Right, first, second, third));
                if (!projected)
                {
                    Log("Skipped: the screen/Canvas viewport cannot be projected onto Shop.");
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
                    CopyStockArtwork(stock[2], shopPane);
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

                    artFrames = 0;
                    artReady = false;
                    artFactory = Singleton<CardViewFactory>.Instance;
                    if (artFactory != null)
                        factionCard = artFactory.GetFactionCardView(EFactionId.NorthernRealms);
                    if (factionCard == null) Log("The original faction card render is unavailable in MainMenu.");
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

            private static void CopyStockArtwork(UIMainMenuPane source, UIMainMenuPane target)
            {
                var sourceArt = (RawImage)artworkField.GetValue(source);
                var targetArt = (RawImage)artworkField.GetValue(target);
                var sourceLoader = (Component)assetLoaderField.GetValue(source);
                var targetLoader = (Component)assetLoaderField.GetValue(target);
                var icon = sourceLoader == null ? null : sourceLoader.GetComponent<Image>();
                var destination = targetLoader == null ? null : targetLoader.GetComponent<Image>();
                if (icon != null && icon.gameObject.activeSelf && icon.sprite != null && destination != null)
                {
                    // Share only the rendered sprite, not the loader's
                    // references, kind, actions, sale badge or callbacks.
                    destination.sprite = icon.sprite;
                    destination.gameObject.SetActive(true);
                    targetArt.gameObject.SetActive(false);
                    return;
                }
                if (sourceArt == null || !sourceArt.gameObject.activeSelf || sourceArt.texture == null)
                {
                    Log("Open Keg artwork is not ready; retaining REBORN SHOP's native pane frame.");
                    return;
                }
                targetArt.texture = sourceArt.texture;
                targetArt.uvRect = sourceArt.uvRect;
                targetArt.gameObject.SetActive(true);
                if (targetLoader != null) targetLoader.gameObject.SetActive(false);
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

            private bool TryViewport(out Box viewport)
            {
                viewport = default(Box);
                Rect pixels = canvas.pixelRect;
                Vector2 min, max;
                Camera camera = canvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : canvas.worldCamera;
                if (canvas.renderMode != RenderMode.ScreenSpaceOverlay && camera == null) return false;
                if (!RectTransformUtility.ScreenPointToLocalPointInRectangle(content,
                    new Vector2(Math.Max(0, pixels.xMin), Math.Max(0, pixels.yMin)), camera, out min) ||
                    !RectTransformUtility.ScreenPointToLocalPointInRectangle(content,
                    new Vector2(Math.Min(Screen.width, pixels.xMax), Math.Min(Screen.height, pixels.yMax)), camera, out max))
                    return false;
                viewport = new Box(min.x, min.y, max.x, max.y);
                for (Transform current = content; current != null; current = current.parent)
                {
                    var mask = current.GetComponent<Mask>();
                    var rectangular = current.GetComponent<RectMask2D>();
                    if ((mask != null && mask.isActiveAndEnabled) || (rectangular != null && rectangular.isActiveAndEnabled))
                        viewport = viewport.Intersect(Bounds(current));
                }
                return viewport.Width > 0 && viewport.Height > 0;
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
                bool visible = Visible();
                if (menuVisible && !visible)
                {
                    ClosePopup(false);
                    RemovePanes();
                    attempted = false;
                }
                menuVisible = visible;
                if (!visible) readyFrames = 0;
                bool resized = width != Screen.width || height != Screen.height || fullscreen != Screen.fullScreen ||
                    (canvas != null && (scale != canvas.scaleFactor || canvasPixels != canvas.pixelRect));
                if (resized && attempted)
                {
                    ClosePopup(false);
                    RemovePanes();
                    attempted = false;
                    readyFrames = 0;
                }
                if (!attempted && visible && owner.ParentSection.ParentContentPanel.GetTransitionPercentage() >= 0.99f
                    && ++readyFrames >= 2)
                {
                    attempted = true;
                    width = Screen.width;
                    height = Screen.height;
                    fullscreen = Screen.fullScreen;
                    AddPanes();
                    if (canvas != null) { scale = canvas.scaleFactor; canvasPixels = canvas.pixelRect; }
                }
                if (pane != null && factionCard != null && !artReady)
                {
                    if (factionCard.TextureLoaded && factionCard.GetCurrentTexture() != null)
                    {
                        ((RawImage)artworkField.GetValue(pane)).texture = factionCard.GetCurrentTexture();
                        artReady = true;
                    }
                    else if (++artFrames > 180)
                    {
                        ReleaseArt();
                        Log("Original faction card texture did not become ready.");
                    }
                }
                if (ownPopup != null && popup != null)
                {
                    var control = (PopupControl)popupControlField.GetValue(popup);
                    if (control == null || !ReferenceEquals(control.CurrentPopupData, ownPopup))
                        ClosePopup(false);
                }
                if (restoreFocus && visible && pane != null && popup != null)
                {
                    var control = (PopupControl)popupControlField.GetValue(popup);
                    if (control != null && control.Visibility == CrimsonUIBehaviour.EVisibility.Hidden)
                    {
                        restoreFocus = false;
                        pane.Select();
                    }
                }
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
                    Canvas popupCanvas = control.GetComponentInParent<Canvas>();
                    RectTransform parent = popupCanvas == null ? null : popupCanvas.rootCanvas.transform as RectTransform;
                    if (parent == null || control.transform == parent)
                        throw new InvalidOperationException("The native popup Canvas is unavailable.");
                    Transform popupBranch = control.transform;
                    while (popupBranch.parent != parent) popupBranch = popupBranch.parent;

                    ownPopup = new PopupData { title = title, titleIsLocKey = false, messageIsLocKey = false };
                    ownPopup.ValidResults.Add(PopupData.EResult.Cancel);
                    ownPopup.OnDataCleanup.AddListener(PopupCleaned);
                    popup.ShowPopupGeneric(ownPopup);
                    if (ReferenceEquals(control.CurrentPopupData, ownPopup))
                    {
                        backdrop = new GameObject("RebornUI.StarterDeckScreen", typeof(RectTransform), typeof(CanvasRenderer), typeof(Image));
                        RectTransform rect = (RectTransform)backdrop.transform;
                        rect.SetParent(parent, false);
                        rect.SetSiblingIndex(popupBranch.GetSiblingIndex());
                        rect.anchorMin = Vector2.zero;
                        rect.anchorMax = Vector2.one;
                        rect.offsetMin = Vector2.zero;
                        rect.offsetMax = Vector2.zero;
                        Image image = backdrop.GetComponent<Image>();
                        image.color = new Color(0.045f, 0.045f, 0.048f, 1);
                        image.raycastTarget = true;
                    }
                    else ClosePopup(false);
                }
                catch (Exception error)
                {
                    Log("Cannot open Starter Deck: " + error);
                    try { ClosePopup(false); }
                    finally { if (pane != null) pane.SetEnabled(false); }
                }
            }

            private void PopupCleaned()
            {
                ownPopup = null;
                DestroyBackdrop();
                restoreFocus = !closed;
            }

            private void ClosePopup(bool focus)
            {
                PopupData data = ownPopup;
                ownPopup = null;
                try
                {
                    if (data != null)
                    {
                        data.OnDataCleanup.RemoveListener(PopupCleaned);
                        if (popup != null) popup.ClosePopup(data);
                    }
                }
                finally
                {
                    DestroyBackdrop();
                    restoreFocus = focus;
                }
            }

            private void DestroyBackdrop()
            {
                if (backdrop == null) return;
                backdrop.SetActive(false);
                UnityEngine.Object.Destroy(backdrop);
                backdrop = null;
            }

            private void RemovePanes()
            {
                UIMainMenuPane starter = pane, shop = shopPane;
                pane = null;
                shopPane = null;
                try { RemovePane(shop); }
                finally
                {
                    try { RemovePane(starter); }
                    finally { ReleaseArt(); }
                }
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

            private void ReleaseArt()
            {
                if (factionCard != null && artFactory != null) artFactory.ReleaseCardView(factionCard);
                factionCard = null;
            }

            internal void Close()
            {
                closed = true;
                try { ClosePopup(false); }
                finally { RemovePanes(); }
            }
        }
    }
}
