using System;
using System.IO;
using UnityEngine;

public class WAV
{
    public float[] LeftChannel;
    public float[] RightChannel;
    public int ChannelCount;
    public int SampleCount;
    public int Frequency;

    // Construct WAV from byte array
    public WAV(byte[] wav)
    {
        Frequency = BitConverter.ToInt32(wav, 24);
        ChannelCount = BitConverter.ToInt16(wav, 22);
        int pos = 12;

        while (!(wav[pos] == 100 && wav[pos + 1] == 97 && wav[pos + 2] == 116 && wav[pos + 3] == 97))
            pos += 4 + BitConverter.ToInt32(wav, pos + 4);

        pos += 8;

        SampleCount = (wav.Length - pos) / 2;
        if (ChannelCount == 2) SampleCount /= 2;

        LeftChannel = new float[SampleCount];
        if (ChannelCount == 2) RightChannel = new float[SampleCount];

        int i = 0;
        while (pos < wav.Length)
        {
            LeftChannel[i] = BytesToFloat(wav[pos], wav[pos + 1]);
            pos += 2;

            if (ChannelCount == 2)
            {
                RightChannel[i] = BytesToFloat(wav[pos], wav[pos + 1]);
                pos += 2;
            }
            i++;
        }
    }

    private float BytesToFloat(byte first, byte second)
    {
        return (short)((second << 8) | first) / 32768.0f;
    }
}
