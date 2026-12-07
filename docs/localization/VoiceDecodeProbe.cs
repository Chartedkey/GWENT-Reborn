using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.Networking;

// Test component for a private Unity 2017.3.1p2 scene. No Gwent event hooks.
[RequireComponent(typeof(AudioSource))]
public sealed class VoiceDecodeProbe : MonoBehaviour
{
    private readonly Dictionary<string, AudioClip> clips = new Dictionary<string, AudioClip>(StringComparer.Ordinal);
    private static readonly Regex VoiceKey = new Regex(@"\A[A-Za-z0-9_.]+\z");

    public IEnumerator Preload(string folder, string voiceKey, string expectedSha256, Action<bool> completed)
    {
        if (clips.ContainsKey(voiceKey))
        {
            completed(true);
            yield break;
        }

        string path = VerifiedPath(folder, voiceKey, expectedSha256);
        if (path == null)
        {
            completed(false);
            yield break;
        }

        using (UnityWebRequest request = UnityWebRequestMultimedia.GetAudioClip(new Uri(path).AbsoluteUri, AudioType.MPEG))
        {
            yield return request.SendWebRequest();
            if (request.isNetworkError || request.isHttpError)
            {
                completed(false);
                yield break;
            }
            AudioClip clip = DownloadHandlerAudioClip.GetContent(request);
            if (clip == null || clip.samples <= 0 || !isActiveAndEnabled)
            {
                if (clip != null) Destroy(clip);
                completed(false);
                yield break;
            }
            if (clips.ContainsKey(voiceKey)) Destroy(clip);
            else clips.Add(voiceKey, clip);
        }
        completed(true);
    }

    // Invoke the original EN path once when this returns false.
    public bool TryPlay(string selectedVoiceKey, float voiceVolume)
    {
        AudioClip clip;
        if (!isActiveAndEnabled || !clips.TryGetValue(selectedVoiceKey, out clip)) return false;
        AudioSource output = GetComponent<AudioSource>();
        if (output == null || !output.isActiveAndEnabled) return false;
        output.PlayOneShot(clip, Mathf.Clamp01(voiceVolume));
        return true;
    }

    private static string VerifiedPath(string folder, string key, string expectedSha256)
    {
        if (String.IsNullOrEmpty(key) || key.Length > 120 || !VoiceKey.IsMatch(key) ||
            key[0] == '.' || String.IsNullOrEmpty(expectedSha256)) return null;
        try
        {
            string path = Path.GetFullPath(Path.Combine(folder, key + ".mp3"));
            FileInfo file = new FileInfo(path);
            if (!file.Exists || file.Length <= 0 || file.Length > 1024 * 1024 ||
                (file.Attributes & FileAttributes.ReparsePoint) != 0 ||
                (File.GetAttributes(file.DirectoryName) & FileAttributes.ReparsePoint) != 0) return null;
            using (SHA256 algorithm = SHA256.Create())
            using (FileStream input = File.OpenRead(path))
            {
                string hash = BitConverter.ToString(algorithm.ComputeHash(input)).Replace("-", "");
                return String.Equals(hash, expectedSha256, StringComparison.OrdinalIgnoreCase) ? path : null;
            }
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
        catch (ArgumentException) { return null; }
    }

    private void OnDestroy()
    {
        foreach (AudioClip clip in clips.Values) Destroy(clip);
        clips.Clear();
    }
}
