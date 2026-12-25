namespace Yuetu.SimulationTime
{
    internal static class CrackLabModel
    {
        internal const int PatchSize = 251;
        internal const int CellCount = PatchSize * PatchSize;
        internal const int CoarseSize = 25;
        internal const int CoarseNodes = CoarseSize + 1;
        internal const int CoarseNodeDofs = 2 * CoarseNodes * CoarseNodes;

        internal const int MaxSeedsDefault = 3;
        internal const int Seed = 42;
        internal const double FracPercent = 34.0;
        internal const double MortarStrengthMpa = 4.0;
        internal const double InterfaceStrengthMpa = 3.0;
        internal const double MortarEnergy = 180.0;
        internal const double InterfaceEnergy = 120.0;
        internal const double TauSeconds = 4.0;
        internal const double Asymmetry = 0.6;
        internal const double AngleDegrees = 0.0;
        internal const int StressMode = 2;
        internal const double PatchAngleDegrees = 0.0;
        internal const double InitialPressureMpa = 0.05;
    }
}
