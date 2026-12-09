using System;
using System.Collections;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;

namespace SmartARPortfolio
{
    [Serializable]
    public class ProjectItem
    {
        public string title;
        public string description;
        public string tech;
        public string url;
    }

    [Serializable]
    public class CardPayload
    {
        public string card_id;
        public string name;
        public string designation;
        public string company;
        public string phone;
        public string email;
        public string website;
        public string location;
        public string linkedin;
        public string github;
        public string bio;
        public string resume_url;
        public string resume_summary;
        public string[] skills;
        public ProjectItem[] portfolio;
        public bool locked;
    }

    [Serializable]
    public class CardEnvelope
    {
        public CardPayload card;
    }

    /// <summary>
    /// Phase-II Unity 3D + Vuforia C# client connecting Android AR ImageTargets
    /// to the live Flask/PostgreSQL backend without rebuilding the APK.
    /// </summary>
    public class ARPortfolioClient : MonoBehaviour
    {
        [Header("Backend Connection")]
        public string apiBaseUrl = "https://your-deployment-url";
        public string cardId = "AR101";

        public CardPayload CurrentCard { get; private set; }

        public void OnTargetFound()
        {
            StartCoroutine(FetchCardCoroutine(cardId));
        }

        public void OnVirtualButtonClicked(string actionName, string destinationUrl)
        {
            StartCoroutine(RecordEventCoroutine(cardId, actionName, "vuforia_android"));
            if (!string.IsNullOrEmpty(destinationUrl))
            {
                Application.OpenURL(destinationUrl);
            }
        }

        private IEnumerator FetchCardCoroutine(string id)
        {
            string url = $"{apiBaseUrl.TrimEnd('/')}/api/cards/{UnityWebRequest.EscapeURL(id)}";
            using (UnityWebRequest req = UnityWebRequest.Get(url))
            {
                yield return req.SendWebRequest();
                if (req.result == UnityWebRequest.Result.Success)
                {
                    CardEnvelope env = JsonUtility.FromJson<CardEnvelope>(req.downloadHandler.text);
                    CurrentCard = env != null ? env.card : null;
                    Debug.Log($"Loaded AR card for {CurrentCard?.name} (locked={CurrentCard?.locked})");
                }
                else
                {
                    Debug.LogWarning($"ARPortfolioClient fetch failed: {req.error}");
                }
            }
        }

        public IEnumerator UnlockCardCoroutine(string passcode)
        {
            string url = $"{apiBaseUrl.TrimEnd('/')}/api/cards/{UnityWebRequest.EscapeURL(cardId)}/unlock";
            string body = $"{{\"passcode\":\"{passcode}\",\"source\":\"vuforia_android\"}}";
            using (UnityWebRequest req = new UnityWebRequest(url, "POST"))
            {
                req.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(body));
                req.downloadHandler = new DownloadHandlerBuffer();
                req.SetRequestHeader("Content-Type", "application/json");
                yield return req.SendWebRequest();
                if (req.result == UnityWebRequest.Result.Success)
                {
                    CardEnvelope env = JsonUtility.FromJson<CardEnvelope>(req.downloadHandler.text);
                    CurrentCard = env != null ? env.card : null;
                }
            }
        }

        private IEnumerator RecordEventCoroutine(string id, string eventType, string source)
        {
            string url = $"{apiBaseUrl.TrimEnd('/')}/api/cards/{UnityWebRequest.EscapeURL(id)}/events";
            string body = $"{{\"event_type\":\"{eventType}\",\"source\":\"{source}\"}}";
            using (UnityWebRequest req = new UnityWebRequest(url, "POST"))
            {
                req.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(body));
                req.downloadHandler = new DownloadHandlerBuffer();
                req.SetRequestHeader("Content-Type", "application/json");
                yield return req.SendWebRequest();
            }
        }
    }
}
