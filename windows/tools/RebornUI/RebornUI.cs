using System;
using System.IO;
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
                MethodInfo prepare = typeof(AppMainMenuCardsState).GetMethod("PrepareUI",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.DeclaredOnly, null, Type.EmptyTypes, null);
                if (ReferenceEquals(prepare, null) || prepare.ReturnType != typeof(void))
                    throw new MissingMethodException("AppMainMenuCardsState.PrepareUI()");
                Tile.Resolve();
                MethodInfo leave = typeof(AppMainMenuStateV2).GetMethod("OnLeaveState", new[] { typeof(int) });
                if (ReferenceEquals(leave, null) || leave.DeclaringType != typeof(AppMainMenuStateV2))
                    throw new MissingMethodException("AppMainMenuStateV2.OnLeaveState(int)");
                harmony = new HarmonyLib.Harmony(HarmonyId);
                instance = this;
                harmony.Patch(leave, prefix: Hook("LeaveMainMenu"));
                harmony.Patch(prepare, postfix: Hook("CardsPrepared"));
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

        private static void CardsPrepared(AppMainMenuCardsState __instance)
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
                descriptionField, descriptionLocalizationField, artworkField, popupControlField, currentSectionField, binderField;
            private static MethodInfo highlightMethod;
            private static PropertyInfo textProperty;
            private readonly UIMainMenuWindow owner;
            private readonly bool locked;
            private readonly string title;
            private UIMainMenuPane pane;
            private PopupPanel popup;
            private PopupData ownPopup;
            private GameObject backdrop;
            private CardViewFactory artFactory;
            private CardView factionCard;
            private bool artReady, attempted, closed, restoreFocus;
            private bool menuVisible;
            private int width, height, readyFrames, artFrames;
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

            internal static UIMainMenuWindow FindWindow(AppMainMenuCardsState state)
            {
                var section = (UIMainMenuSection)sectionField.GetValue(state);
                if (section == null || section.SectionType != EMainMenuSection.Cards) return null;
                foreach (UIMainMenuWindow window in section.Windows)
                {
                    var panes = window.Panes;
                    if (panes.Count == 3 && panes[0].Kind == EMainMenuPane.DeckBuilder &&
                        panes[1].Kind == EMainMenuPane.CosmeticCollection && panes[2].Kind == EMainMenuPane.Rewards)
                        return window;
                }
                Log("Stock Deck Builder, Trinkets and Rewards were not found in the expected order.");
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

            private void AddPane()
            {
                var content = (RectTransform)contentField.GetValue(owner);
                var prefab = (UIMainMenuPane)prefabField.GetValue(owner);
                if (content == null || prefab == null || artworkField.GetValue(prefab) == null)
                {
                    Log("Skipped: the original pane prefab is unavailable.");
                    return;
                }

                Canvas.ForceUpdateCanvases();
                float right, left, top, bottom;
                Bounds(owner.Panes[2].transform as RectTransform, out left, out right, out bottom, out top);
                if (right <= left || top <= bottom || left < 0 || bottom < 0 || top > Screen.height ||
                    right + (right - left) + 32 > Screen.width)
                {
                    Log("Skipped: the visible menu has no safe room after Rewards at " + Screen.width + "x" + Screen.height + ".");
                    return;
                }

                var existing = new List<Transform>();
                foreach (Transform child in content) existing.Add(child);
                try
                {
                    pane = owner.CreatePane(null, Open, UIMainMenuPane.PaneType.Normal);
                    pane.gameObject.name = "RebornUI.StarterDeck";
                    SetLabel(pane, titleField, titleLocalizationField, title);
                    SetLabel(pane, descriptionField, descriptionLocalizationField, string.Empty);
                    pane.SetEnabled(!locked);
                    width = Screen.width;
                    height = Screen.height;
                    Canvas.ForceUpdateCanvases();
                    if (!Fits())
                    {
                        RemovePane();
                        Log("Skipped: native layout overlaps or clips the fourth pane.");
                        return;
                    }

                    // Use the client's own faction card render, when available
                    // in MainMenu. Keep the native prefab frame and effects.
                    artFactory = Singleton<CardViewFactory>.Instance;
                    if (artFactory != null)
                    {
                        factionCard = artFactory.GetFactionCardView(EFactionId.NorthernRealms);
                    }
                    if (factionCard == null) Log("The original faction card render is unavailable in MainMenu.");
                    Log("Starter Deck pane created (" + (locked ? "locked" : "enabled") + ").");
                }
                catch
                {
                    // CreatePane can throw after parenting the clone, but before registration.
                    if (pane == null)
                    {
                        foreach (Transform child in content)
                        {
                            var partial = child.GetComponent<UIMainMenuPane>();
                            if (!existing.Contains(child) && partial != null && !partial.Kind.HasValue)
                            {
                                pane = partial;
                                break;
                            }
                        }
                    }
                    RemovePane();
                    throw;
                }
            }

            private static void SetLabel(UIMainMenuPane pane, FieldInfo text, FieldInfo localization, string value)
            {
                ((Behaviour)localization.GetValue(pane)).enabled = false;
                textProperty.SetValue(text.GetValue(pane), value, null);
            }

            private void Bounds(RectTransform rect, out float left, out float right, out float bottom, out float top)
            {
                rect.GetWorldCorners(corners);
                Canvas canvas = rect.GetComponentInParent<Canvas>().rootCanvas;
                Camera camera = canvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : canvas.worldCamera;
                Vector2 min = RectTransformUtility.WorldToScreenPoint(camera, corners[0]);
                Vector2 max = RectTransformUtility.WorldToScreenPoint(camera, corners[2]);
                left = min.x; right = max.x; bottom = min.y; top = max.y;
            }

            private bool Fits()
            {
                float last = -1;
                foreach (UIMainMenuPane item in owner.Panes)
                {
                    float left, right, bottom, top;
                    Bounds((RectTransform)item.transform, out left, out right, out bottom, out top);
                    if (left < 0 || right > Screen.width || bottom < 0 || top > Screen.height ||
                        left < last - 1 || right <= left || top <= bottom) return false;
                    last = right;
                }
                return true;
            }

            internal void Update()
            {
                bool visible = Visible();
                if (menuVisible && !visible && ownPopup != null) ClosePopup(false);
                menuVisible = visible;
                if (!visible) readyFrames = 0;
                if (!attempted && visible && owner.ParentSection.ParentContentPanel.GetTransitionPercentage() >= 0.99f
                    && ++readyFrames >= 2)
                {
                    attempted = true;
                    AddPane();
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
                if (pane != null && visible && (width != Screen.width || height != Screen.height))
                {
                    width = Screen.width;
                    height = Screen.height;
                    Canvas.ForceUpdateCanvases();
                    if (!Fits())
                    {
                        ClosePopup(false);
                        RemovePane();
                        Log("Removed after resize: native layout no longer fits.");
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

            private void RemovePane()
            {
                try
                {
                    if (pane == null) return;
                    UIMainMenuPane owned = pane;
                    pane = null;
                    try
                    {
                        owned.gameObject.SetActive(false);
                        if (owner != null)
                        {
                            if (owner.CurrentlySelectedChild == owned && Visible() && owner.Panes.Count >= 3)
                                owner.Panes[2].Select();
                            var binder = (RedTools.EventBinder)binderField.GetValue(owner);
                            var highlight = (Action<UIMainMenuPane, bool>)Delegate.CreateDelegate(
                                typeof(Action<UIMainMenuPane, bool>), owner, highlightMethod);
                            binder.UnBind(owned.OnHighlightChanged, highlight);
                            owner.Panes.Remove(owned);
                            if (owner.GetChildren().Contains(owned)) owner.RemoveChild(owned);
                        }
                    }
                    finally { UnityEngine.Object.Destroy(owned.gameObject); }
                }
                finally { ReleaseArt(); }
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
                finally { RemovePane(); }
            }
        }
    }
}
