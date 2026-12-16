using System;
using System.Globalization;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

// The system compiler has no project file to set modern TLS defaults.
[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

namespace PhaseCodex
{
    sealed class Access
    {
        public string key { get; set; }
        public string model { get; set; }

        public string ClientModel()
        {
            if (!Regex.IsMatch(key ?? "", @"\A[!-~]{32,192}\z") ||
                !Regex.IsMatch(model ?? "", @"\A[\w.-]+/[\w.-]+\z"))
                throw new InvalidDataException("未能确认返回的密钥或模型。请联系管理员。");
            // Use the Codex built-in model metadata. Magpie enforces the full provider/model allowlist.
            return model.Split('/')[1];
        }
    }

    sealed class Activation
    {
        public string site { get; set; }
        public string ticket { get; set; }
        public string expires { get; set; }

        static T Read<T>(Stream input) where T : class
        {
            var bytes = new byte[4097];
            int count = 0;
            while (count < bytes.Length)
            {
                int n = input.Read(bytes, count, bytes.Length - count);
                if (n == 0) break;
                count += n;
            }
            if (count == bytes.Length) throw new InvalidDataException("配置数据过长。");
            var json = new JavaScriptSerializer { RecursionLimit = 4 };
            T value = json.Deserialize<T>(new UTF8Encoding(false, true).GetString(bytes, 0, count));
            if (value == null) throw new InvalidDataException("未找到有效的配置数据。");
            return value;
        }

        public static Activation Load(string path)
        {
            using (var input = File.OpenRead(path))
            {
                var data = Read<Activation>(input);
                data.Validate();
                return data;
            }
        }

        public void Validate()
        {
            Uri origin;
            DateTimeOffset end;
            if (!Regex.IsMatch(site ?? "", @"\Ahttps://[a-zA-Z0-9.-]+(:[0-9]{1,5})?/\z") ||
                !Uri.TryCreate(site, UriKind.Absolute, out origin) || origin.Port == 0 || origin.Host.Length > 253 ||
                !Regex.IsMatch(ticket ?? "", @"\A[a-zA-Z0-9_-]{43}\z") ||
                !DateTimeOffset.TryParse(expires, CultureInfo.InvariantCulture, DateTimeStyles.None, out end))
                throw new InvalidDataException("配置包无效，请从自己的 Phase 站点重新下载。");
            if (end <= DateTimeOffset.UtcNow)
                throw new InvalidDataException("激活码已过期。请在 Phase 重新下载，5 分钟内完成配置。");
        }

        public Access Redeem()
        {
            Validate();
            var request = WebRequest.CreateHttp(site + "api/codex/activate/");
            request.Method = "POST";
            request.ContentLength = 0;
            request.AllowAutoRedirect = false;
            request.Timeout = 30000;
            request.ReadWriteTimeout = 15000;
            request.Headers[HttpRequestHeader.Authorization] = "Bearer " + ticket;
            try
            {
                // ReadWriteTimeout alone resets on each response fragment.
                using (var deadline = new System.Threading.Timer(_ => request.Abort(), null,
                    request.Timeout, System.Threading.Timeout.Infinite))
                using (var response = (HttpWebResponse)request.GetResponse())
                {
                    if (response.StatusCode != HttpStatusCode.Created)
                        throw new InvalidDataException("站点未确认激活，请重新核对站点。");
                    using (var input = response.GetResponseStream()) return Read<Access>(input);
                }
            }
            catch (WebException error)
            {
                using (var response = error.Response as HttpWebResponse)
                {
                    if (response != null && response.StatusCode == HttpStatusCode.Forbidden)
                        throw new InvalidDataException("激活码已用过、已失效或授权已暂停，请在 Phase 核对。");
                    if (response != null && (int)response.StatusCode == 429)
                        throw new InvalidDataException("刚刷新过密钥，请稍等片刻再试。");
                }
                throw new InvalidDataException("未能确认激活。请检查网络和站点，在 Phase 核对密钥状态后重试。");
            }
        }
    }
}
